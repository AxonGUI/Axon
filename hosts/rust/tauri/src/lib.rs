//! Axon 的 Tauri 2 宿主。
//!
//! 窗口由 Tauri（wry/WebKitGTK、WebView2、WKWebView）提供；页面通过
//! `axon://localhost/...` 加载，JS 调 `window.__TAURI__.core.invoke("axon_handle", {raw})`
//! 进入本进程的内核，回包用 `eval("window.__axonSignal('reply', …)")` 推回。
//!
//! 控制器用 `sdk/rust` 的 `#[axon::controller]` 写；宿主只负责窗口、协议与回推。

use std::path::{Path, PathBuf};
use std::sync::Arc;

use axon_controller::Host;

pub mod assets;
mod cross;
pub mod events;
pub mod runtime;
pub mod store;
pub mod test_controller;
use cross::{Cross, CrossServer};
use tauri::{Manager, WebviewWindow};

/// 自定义协议在 Windows 上映射成 `http://<scheme>.localhost`，macOS/Linux 用 `scheme://localhost`。
///
/// 模板/应用只需要 `builder(controllers, web_root).run(generate_context!())`。
fn platform_url(page: &str) -> String {
    #[cfg(windows)]
    {
        format!("http://axon.localhost/{page}")
    }
    #[cfg(not(windows))]
    {
        format!("axon://localhost/{page}")
    }
}

fn page_url() -> String {
    platform_url(&std::env::var("AXON_PAGE").unwrap_or_else(|_| "index.html".into()))
}

fn codec_on() -> bool {
    std::env::var("AXON_CODEC")
        .map(|v| v != "0")
        .unwrap_or(true)
}

fn web_root() -> PathBuf {
    std::env::var("AXON_WEB_ROOT")
        .map(PathBuf::from)
        .unwrap_or_else(|_| PathBuf::from("web"))
}

fn mime(path: &std::path::Path) -> &'static str {
    match path.extension().and_then(|ext| ext.to_str()).unwrap_or("") {
        "html" => "text/html; charset=utf-8",
        "js" | "mjs" => "text/javascript; charset=utf-8",
        "css" => "text/css; charset=utf-8",
        "json" => "application/json",
        "svg" => "image/svg+xml",
        "png" => "image/png",
        "ico" => "image/x-icon",
        "wasm" => "application/wasm",
        _ => "application/octet-stream",
    }
}

fn serve_file(path: &std::path::Path) -> Option<Vec<u8>> {
    let root = web_root();
    let joined = root.join(path);
    let canonical = joined.canonicalize().ok()?;
    let root = root.canonicalize().ok()?;
    if !canonical.starts_with(&root) {
        return None;
    }
    std::fs::read(canonical).ok()
}

#[tauri::command]
fn axon_return(state: tauri::State<'_, AppState>, raw: String) -> String {
    // 前端回包：先看是不是跨窗口调用的等待项，再交给 Rust 控制器 → 前端的通道。
    if !state.cross.resolve_return(&raw) {
        axon_controller::js::resolve_return(&raw);
    }
    "{}".into()
}

#[tauri::command]
fn axon_smoke_done(app: tauri::AppHandle, ok: bool, detail: String) {
    println!("SMOKE {} {}", if ok { "PASS" } else { "FAIL" }, detail);
    app.exit(if ok { 0 } else { 1 });
}

/// 开窗验收的收尾：页面里的 `window.__axonVerify()` 返回真值就 exit 0。
/// 只给验证/模板 CI 用（`AXON_VERIFY=1`），正常运行不触发。
#[tauri::command]
fn axon_verify_progress(name: String, ok: serde_json::Value) {
    println!("REC {name} {ok}");
}

#[tauri::command]
fn axon_verify_done(app: tauri::AppHandle, ok: bool, detail: String) {
    println!("VERIFY {} {}", if ok { "PASS" } else { "FAIL" }, detail);
    app.exit(if ok { 0 } else { 1 });
}

/// 把内核的单条回执转成前端认识的 `[id, "resolve"|"reject", value]`。
fn reply_tuple(response: &serde_json::Value) -> serde_json::Value {
    let id = response
        .get("id")
        .cloned()
        .unwrap_or(serde_json::Value::Null);
    if response
        .get("ok")
        .and_then(|ok| ok.as_bool())
        .unwrap_or(false)
    {
        return serde_json::json!([
            id,
            "resolve",
            response
                .get("value")
                .cloned()
                .unwrap_or(serde_json::Value::Null)
        ]);
    }
    let error = response
        .get("error")
        .cloned()
        .unwrap_or(serde_json::Value::Null);
    let kind = error
        .get("type")
        .and_then(|v| v.as_str())
        .unwrap_or("Error");
    let message = error.get("message").and_then(|v| v.as_str()).unwrap_or("");
    let traceback = error
        .get("traceback")
        .and_then(|v| v.as_str())
        .unwrap_or("");
    let detail = if traceback.is_empty() {
        format!("{kind}: {message}")
    } else {
        format!("{kind}: {message}\n{traceback}")
    };
    serde_json::json!([id, "reject", detail])
}

/// store 走宿主自己的表：JS 侧的 `__AxonStore_<id>__` 与 TestController 的
/// `store_read/store_write` 必须看到同一份数据；其余请求交给 Rust 内核。
fn dispatch_store(host: &axon_controller::Host, raw: &str, cross: &Cross, label: &str) -> String {
    let parsed: serde_json::Value = serde_json::from_str(raw).unwrap_or(serde_json::Value::Null);
    let controller = parsed
        .get("controller_id")
        .and_then(|v| v.as_str())
        .unwrap_or("");
    let call_id = parsed
        .get("call_id")
        .cloned()
        .unwrap_or(serde_json::Value::Null);
    let resolve = |value: serde_json::Value| {
        serde_json::json!({"id": call_id, "ok": true, "value": value}).to_string()
    };
    // 前端握手（与 Python 宿主 AxonEnv 同形）：codec(true/false) 记下「前端也会解压」，
    // ready 表示前端通道就绪。两者都只需要回一条 resolve。
    if controller == "AxonEnv" {
        let prop = parsed.get("prop").and_then(|v| v.as_str()).unwrap_or("");
        if prop == "codec" {
            let enabled = parsed
                .get("args")
                .and_then(|a| a.as_array())
                .and_then(|a| a.first())
                .and_then(|v| v.as_bool())
                .unwrap_or(false);
            test_controller::set_js_codec(enabled);
        } else if prop == "ready" {
            // 页面完成了 AxonInit()：跨窗口调用可以落到这个窗口了（三宿主同一语义）。
            cross.mark_ready(label);
        }
        return resolve(serde_json::Value::Null);
    }
    if controller == "PYAxonStoreSyncManager" {
        let func = parsed
            .get("func")
            .or_else(|| parsed.get("prop"))
            .and_then(|v| v.as_str())
            .unwrap_or("");
        let args = parsed
            .get("args")
            .and_then(|a| a.as_array())
            .cloned()
            .unwrap_or_default();
        let id = args.first().and_then(|v| v.as_str()).unwrap_or("");
        let web = args.get(1).and_then(|v| v.as_str()).unwrap_or("");
        match func {
            "createStore" => crate::store::create(id, web),
            "deleteStore" => crate::store::remove_web(id, web),
            _ => {}
        }
        return resolve(serde_json::Value::Null);
    }
    if let Some(id) = controller
        .strip_prefix("__AxonStore_")
        .and_then(|rest| rest.strip_suffix("__"))
    {
        let func = parsed
            .get("func")
            .or_else(|| parsed.get("prop"))
            .and_then(|v| v.as_str())
            .unwrap_or("");
        let args = parsed
            .get("args")
            .and_then(|v| v.as_array())
            .cloned()
            .unwrap_or_default();
        if func == "set" && args.len() >= 2 {
            let key = args[0].as_str().unwrap_or("").to_string();
            crate::store::write(id, &key, args[1].clone());
            return resolve(serde_json::Value::Null);
        }
        return serde_json::json!({"id": call_id, "ok": false, "error": {"type": "RuntimeError", "message": format!("store 不支持的操作: {func}")}}).to_string();
    }
    python_compat(&parsed, host.dispatch_line(raw))
}

/// 把内核风格的协议错误（`method_not_found: nope`）翻成与 Python 宿主同样的文案：
/// `RuntimeError: Property nope of Controller X of Web Y not found`。
/// 前端 `AxonRemoteError` 只把首行当 `message`、traceback 进 `detail`，两端一致
/// 才是同一语义。SDK 的协议错误保持内核原文（conformance 依赖它），这一翻译只放在
/// 宿主的分派出口。
fn python_compat(parsed: &serde_json::Value, response: String) -> String {
    let Ok(mut value) = serde_json::from_str::<serde_json::Value>(&response) else {
        return response;
    };
    if value
        .get("ok")
        .and_then(serde_json::Value::as_bool)
        .unwrap_or(false)
    {
        return response;
    }
    let web = parsed
        .get("web_name")
        .and_then(serde_json::Value::as_str)
        .unwrap_or("");
    let controller = parsed
        .get("controller_id")
        .or_else(|| parsed.get("controller"))
        .and_then(serde_json::Value::as_str)
        .unwrap_or("");
    let Some(error) = value.get_mut("error") else {
        return response;
    };
    let kind = error
        .get("type")
        .and_then(serde_json::Value::as_str)
        .unwrap_or("");
    if kind != "AxonInvokeError" {
        return response;
    }
    let message = error
        .get("message")
        .and_then(serde_json::Value::as_str)
        .unwrap_or("");
    let text = if let Some(prop) = message
        .strip_prefix("method_not_found: ")
        .or_else(|| message.strip_prefix("property_not_found: "))
    {
        format!("Property {prop} of Controller {controller} of Web {web} not found")
    } else if let Some(rest) = message.strip_prefix("unknown_controller: ") {
        if rest.is_empty() || rest.starts_with("未指定") {
            return response;
        }
        format!("Controller {rest} of Web {web} not found")
    } else {
        return response;
    };
    let traceback = format!(
        "Traceback (most recent call last):\n  File \"<rust host>\", line 0, in dispatch\nRuntimeError: {text}"
    );
    *error = serde_json::json!({
        "type": "RuntimeError",
        "message": text,
        "traceback": traceback,
    });
    serde_json::to_string(&value).unwrap_or(response)
}

#[tauri::command]
fn axon_handle(
    app: tauri::AppHandle,
    window: WebviewWindow,
    state: tauri::State<'_, AppState>,
    raw: String,
) -> String {
    // 分派放到工作线程：控制器里可能反过来等前端（`js::call`），
    // 若在 IPC 线程上阻塞，`axon_return` 会排在后面，直到超时才被处理。
    let host = Arc::clone(&state.host);
    let cross = Arc::clone(&state.cross);
    let label = window.label().to_string();
    std::thread::spawn(move || {
        if std::env::var_os("AXON_DEBUG").is_some() {
            println!("REQ {}", raw.chars().take(120).collect::<String>());
        }
        let parsed: serde_json::Value =
            serde_json::from_str(&raw).unwrap_or(serde_json::Value::Null);
        // 前端的同轮合并把多条调用装成 { batch: [...] }，回执必须走 'replyBatch'，
        // 否则 JS 侧每条都等一个永远不来的单条回执。
        let (signal, tuples) = match parsed.get("batch").and_then(|b| b.as_array()) {
            Some(items) => {
                let tuples: Vec<serde_json::Value> = items
                    .iter()
                    .map(|item| {
                        let text = item.to_string();
                        let response: serde_json::Value =
                            serde_json::from_str(&dispatch_store(&host, &text, &cross, &label))
                                .unwrap_or(serde_json::Value::Null);
                        reply_tuple(&response)
                    })
                    .collect();
                ("replyBatch", tuples)
            }
            None => {
                let response: serde_json::Value =
                    serde_json::from_str(&dispatch_store(&host, &raw, &cross, &label))
                        .unwrap_or(serde_json::Value::Null);
                ("reply", vec![reply_tuple(&response)])
            }
        };
        let payload = if signal == "replyBatch" {
            serde_json::to_string(&tuples).unwrap_or_else(|_| "[]".into())
        } else {
            serde_json::to_string(&tuples[0]).unwrap_or_else(|_| "[]".into())
        };
        let script = format!(
            "window.__axonSignal && window.__axonSignal({}, {})",
            serde_json::to_string(signal).unwrap_or_else(|_| "\"reply\"".into()),
            serde_json::to_string(&payload).unwrap_or_else(|_| "\"[]\"".into())
        );
        // 回推必须落到主线程：WebKitGTK 下从工作线程直接 eval 会偶发丢失。
        if std::env::var_os("AXON_DEBUG").is_some() {
            println!("REPLY {}", payload.chars().take(80).collect::<String>());
        }
        let w = window.clone();
        let _ = app.run_on_main_thread(move || {
            let _ = w.eval(&script);
        });
        // 宿主侧写 store 后要推 `setFromPeer`：走前端已支持的入站通道 `__axonInbound`。
        for call in test_controller::take_store_inbound() {
            let json = call.to_string();
            let w = window.clone();
            let _ = app.run_on_main_thread(move || {
                let quoted = serde_json::to_string(&json).unwrap_or_else(|_| "\"{}\"".into());
                let _ = w.eval(format!(
                    "window.__axonInbound && window.__axonInbound({quoted})"
                ));
            });
        }
    });
    "{}".into()
}

const VERIFY_SCRIPT: &str = r#"(() => {
  // 同一文档只启动一个验证循环：Windows 上同 URL 导航会让 on_page_load(Finished)
  // 再触发一次，第二次注入的轮询会和第一次并发调用 __axonVerify（抢同一页的状态）。
  if (window.__AXON_VERIFY_STARTED) return;
  window.__AXON_VERIFY_STARTED = true;
  const t0 = Date.now();
  const iv = setInterval(() => {
    const fn = window.__axonVerify;
    if (fn) {
      clearInterval(iv);
      Promise.resolve().then(fn).then((ok) => window.__TAURI__.core.invoke('axon_verify_done', { ok: !!ok, detail: JSON.stringify(ok) }))
        .catch((e) => window.__TAURI__.core.invoke('axon_verify_done', { ok: false, detail: String(e) }));
    } else if (Date.now() - t0 > 20000) {
      clearInterval(iv);
      window.__TAURI__.core.invoke('axon_verify_done', { ok: false, detail: 'no __axonVerify' });
    }
  }, 100);
})();"#;

struct AppState {
    caps: std::sync::Mutex<Vec<&'static str>>,
    /// 每个窗口最近一次页面加载：`{ok, url}`（与 Python 宿主的 `last_load` 同义）。
    last_load: std::sync::Mutex<std::collections::HashMap<String, serde_json::Value>>,

    host: Arc<Host>,
    cross: Arc<Cross>,
}

/// 窗口控制：close/minimize/maximize/unmaximize/fullscreen/unfullscreen/focus/hide/show。
#[tauri::command]
fn axon_window_control(
    app: tauri::AppHandle,
    label: String,
    op: String,
) -> Result<serde_json::Value, String> {
    let window = app
        .get_webview_window(&label)
        .ok_or_else(|| format!("窗口 {label} 不存在"))?;
    let err = |e: tauri::Error| e.to_string();
    match op.as_str() {
        "close" => window.close().map_err(err)?,
        "minimize" => window.minimize().map_err(err)?,
        "maximize" => window.maximize().map_err(err)?,
        "unmaximize" => window.unmaximize().map_err(err)?,
        "fullscreen" => window.set_fullscreen(true).map_err(err)?,
        "unfullscreen" => window.set_fullscreen(false).map_err(err)?,
        "focus" => window.set_focus().map_err(err)?,
        "hide" => window.hide().map_err(err)?,
        "show" => window.show().map_err(err)?,
        other => return Err(format!("未知窗口操作 {other}")),
    }
    Ok(serde_json::json!({ "ok": true }))
}

#[tauri::command]
fn axon_window_state(app: tauri::AppHandle, label: String) -> Result<serde_json::Value, String> {
    let window = app
        .get_webview_window(&label)
        .ok_or_else(|| format!("窗口 {label} 不存在"))?;
    let err = |e: tauri::Error| e.to_string();
    let scale = window.scale_factor().map_err(err)?;
    let outer = window.outer_position().map_err(err)?;
    let inner = window.inner_size().map_err(err)?;
    let logical = |v: f64| -> i64 { (v / scale).round() as i64 };
    Ok(serde_json::json!({
        "visible": window.is_visible().map_err(err)?,
        "minimized": window.is_minimized().map_err(err)?,
        "maximized": window.is_maximized().map_err(err)?,
        "fullscreen": window.is_fullscreen().map_err(err)?,
        "focused": window.is_focused().map_err(err)?,
        // 字段形状与 Python 宿主一致（docs/design/ui-thread-and-shell.md「window_state」）：
        // alwaysOnTop / resizable，几何用逻辑坐标；缩放倍数在 screens() 里给。
        "alwaysOnTop": window.is_always_on_top().map_err(err)?,
        "resizable": window.is_resizable().map_err(err)?,
        "x": logical(outer.x as f64),
        "y": logical(outer.y as f64),
        "width": logical(inner.width as f64),
        "height": logical(inner.height as f64),
    }))
}

/// 屏幕列表（逻辑坐标与 DPI 缩放），与 Python 宿主的 `screens()` 同形。
#[tauri::command]
fn axon_screens(app: tauri::AppHandle) -> Result<serde_json::Value, String> {
    let err = |e: tauri::Error| e.to_string();
    let primary = app.primary_monitor().map_err(err)?;
    let monitors = app.available_monitors().map_err(err)?;
    let mut out = Vec::new();
    for monitor in monitors {
        let pos = monitor.position();
        let size = monitor.size();
        let is_primary = primary
            .as_ref()
            .map(|p| p.position() == pos && p.size() == size)
            .unwrap_or(false);
        out.push(serde_json::json!({
            "x": pos.x,
            "y": pos.y,
            "width": size.width,
            "height": size.height,
            "scale": monitor.scale_factor(),
            "primary": is_primary,
        }));
    }
    Ok(serde_json::json!(out))
}

/// 最近一次页面加载结果；没记录过时 `ok` 为 null，与 Python 宿主一致。
#[tauri::command]
fn axon_last_load(state: tauri::State<'_, AppState>, label: String) -> serde_json::Value {
    state
        .last_load
        .lock()
        .ok()
        .and_then(|map| map.get(&label).cloned())
        .unwrap_or_else(|| serde_json::json!({ "ok": null, "url": "" }))
}

pub fn builder(
    controllers: Vec<Box<dyn axon_controller::Server>>,
    web_root: impl Into<PathBuf>,
) -> tauri::Builder<tauri::Wry> {
    let web_root: PathBuf = web_root.into();
    let cross = Arc::new(Cross::default());
    let mut controllers = controllers;
    controllers.push(Box::new(CrossServer(Arc::clone(&cross))));
    controllers.push(Box::new(test_controller::AxonEvent));
    let host = Arc::new(
        Host::with_codec(
            controllers,
            std::env::var("AXON_CODEC")
                .map(|v| v != "0")
                .unwrap_or(true),
        )
        .expect("控制器注册失败（重名或空注册表）"),
    );
    // AXON_REMOTE="命令 参数…"：spawn 一个 stdio 控制器进程，请求按 controller 路由过去。
    if let Ok(spec) = std::env::var("AXON_REMOTE") {
        let mut parts = spec.split_whitespace();
        if let Some(command) = parts.next() {
            let args: Vec<String> = parts.map(str::to_string).collect();
            match host.spawn_remote(command, &args, &[]) {
                Ok(names) => eprintln!("[axon] 远程控制器已接入: {names}"),
                Err(error) => eprintln!("[axon] 远程控制器启动失败: {error}"),
            }
        }
    }
    tauri::Builder::default()
        .manage(AppState {
            host,
            cross: Arc::clone(&cross),
            caps: std::sync::Mutex::new(Vec::new()),
            last_load: std::sync::Mutex::new(std::collections::HashMap::new()),
        })
        .register_uri_scheme_protocol("axon", move |_app, request| {
            // axon://asset/<token>/<name> → 资产（可带 Range）；其余是页面静态文件。
            let uri = request.uri().clone();
            let is_asset = uri.host() == Some("asset") || uri.path().starts_with("/asset/");
            if is_asset {
                let range = request
                    .headers()
                    .get("range")
                    .and_then(|v| v.to_str().ok())
                    .map(str::to_string);
                if let Some((status, headers, body)) =
                    assets::serve(&uri.to_string(), range.as_deref())
                {
                    let mut builder = tauri::http::Response::builder().status(status);
                    for (name, value) in headers {
                        builder = builder.header(name, value);
                    }
                    return builder.body(body).unwrap();
                }
                return tauri::http::Response::builder()
                    .status(404)
                    .header("access-control-allow-origin", "*")
                    .body(b"not found".to_vec())
                    .unwrap();
            }
            let path = request.uri().path().trim_start_matches('/');
            let path = if path.is_empty() { "index.html" } else { path };
            let Some(body) = serve_file(&web_root.join(path)) else {
                return tauri::http::Response::builder()
                    .status(404)
                    .body(b"not found".to_vec())
                    .unwrap();
            };
            let mime = mime(Path::new(path));
            tauri::http::Response::builder()
                .header("content-type", mime)
                .header("access-control-allow-origin", "*")
                .body(body)
                .unwrap()
        })
        .invoke_handler(tauri::generate_handler![
            axon_handle,
            axon_return,
            axon_smoke_done,
            axon_verify_done,
            axon_verify_progress,
            axon_window_control,
            axon_window_state,
            axon_screens,
            axon_last_load
        ])
        .on_page_load(|webview, payload| {
            if payload.event() == tauri::webview::PageLoadEvent::Started {
                // 开始加载/重载：窗口还没就绪，跨窗口调用立即失败而不是等超时。
                let label = webview.label().to_string();
                webview
                    .app_handle()
                    .state::<AppState>()
                    .cross
                    .mark_not_ready(&label);
                return;
            }
            if payload.event() != tauri::webview::PageLoadEvent::Finished {
                return;
            }
            let app = webview.app_handle();
            let caps = app.state::<AppState>().caps.lock().unwrap().clone();
            let label = webview.label().to_string();
            // 运行时新建的窗口（例如 cross_open 开的第二个窗口）也要进跨窗口注册表。
            if let Some(window) = app.get_webview_window(&label) {
                app.state::<AppState>()
                    .cross
                    .register_window(&label, window);
            }
            let env = serde_json::json!({
                "web_name": label,
                "host": "tauri",
                "protocol_version": 2,
                "caps": caps,
                "supports_codec": codec_on(),
                "supports_codec_ret": codec_on(),
            });
            let verify_flag = if std::env::var("AXON_VERIFY").as_deref() == Ok("1") {
                "true"
            } else {
                "false"
            };
            let _ = webview.eval(format!(
                "window.__axonHostEnv = {env}; window.__AXON_VERIFY = {verify_flag};"
            ));
            if std::env::var("AXON_VERIFY").as_deref() == Ok("1") {
                // 应用自己的验收脚本：一个 JS 文件，在页面加载后先注入，
                // 由它定义 `window.__axonVerify`（同步/异步均可），再交给下面的轮询收尾。
                if let Ok(path) = std::env::var("AXON_VERIFY_JS") {
                    match std::fs::read_to_string(&path) {
                        Ok(script) => {
                            let _ = webview.eval(script);
                        }
                        Err(error) => eprintln!("AXON_VERIFY_JS 读不到 {path}: {error}"),
                    }
                }
                let _ = webview.eval(VERIFY_SCRIPT);
            }
            // 记录这次加载是否真的拿到了页面：axon/axon.localhost 是磁盘 web_root，
            // 不存在的路径就是 404（错误页照样触发 Finished，不能洗成 ok=true）。
            let url = payload.url().clone();
            let raw_path = url.path().trim_start_matches('/');
            let file_path = if raw_path.is_empty() {
                "index.html"
            } else {
                raw_path
            };
            let disk_scheme = url.scheme() == "axon" || url.host_str() == Some("axon.localhost");
            let ok = if disk_scheme {
                crate::web_root().join(file_path).exists()
            } else {
                true
            };
            let state = app.state::<AppState>();
            if let Ok(mut map) = state.last_load.lock() {
                map.insert(
                    label.clone(),
                    serde_json::json!({"ok": ok, "url": url.to_string()}),
                );
            }
            let event = if ok {
                serde_json::json!({
                    "type": "call",
                    "controller_id": "AxonEvent",
                    "prop": "dispatchEvent",
                    "args": ["loadFinished"],
                })
            } else {
                serde_json::json!({
                    "type": "call",
                    "controller_id": "AxonEvent",
                    "prop": "dispatchEvent",
                    "args": ["loadFailed", {"webName": label, "url": url.to_string()}],
                })
            };
            let quoted =
                serde_json::to_string(&event.to_string()).unwrap_or_else(|_| "\"{}\"".into());
            let _ = webview.eval(format!(
                "window.__axonInbound && window.__axonInbound({quoted})"
            ));
        })
        .setup(|app| {
            let state = app.state::<AppState>();
            let main_label = std::env::var("AXON_MAIN_LABEL").ok().unwrap_or_else(|| {
                if app.get_webview_window("main").is_some() {
                    "main".into()
                } else {
                    app.webview_windows()
                        .keys()
                        .find(|label| label.as_str() != "second" && label.as_str() != "bad")
                        .cloned()
                        .unwrap_or_else(|| "main".into())
                }
            });
            crate::runtime::init(
                app.handle().clone(),
                Arc::clone(&state.cross),
                main_label.clone(),
            );
            let tray_ok = tauri::tray::TrayIconBuilder::new()
                .icon(tauri::image::Image::new_owned(
                    vec![0u8; 16 * 16 * 4],
                    16,
                    16,
                ))
                .build(app)
                .is_ok();
            let mut caps = vec!["window.control", "asset", "scheme.range"];
            if codec_on() {
                caps.push("codec");
            }
            if app
                .available_monitors()
                .map(|m| !m.is_empty())
                .unwrap_or(false)
            {
                caps.push("window.screens");
            }
            if tray_ok {
                caps.push("tray");
            }
            *app.state::<AppState>().caps.lock().unwrap() = caps.clone();
            if std::env::var("AXON_TAURI_SECOND").as_deref() == Ok("1") {
                let url = page_url().parse().expect("合法 URL");
                let _ = tauri::WebviewWindowBuilder::new(
                    app,
                    "second",
                    tauri::WebviewUrl::External(url),
                )
                .title("Axon · second")
                .inner_size(420.0, 260.0)
                .build();
            }
            if std::env::var("AXON_TAURI_BAD").as_deref() == Ok("1") {
                // 加载一个不存在的页面：验证 last_load.ok=false 与 loadFailed。
                let url = platform_url("__axon_missing__.html")
                    .parse()
                    .expect("合法 URL");
                let _ =
                    tauri::WebviewWindowBuilder::new(app, "bad", tauri::WebviewUrl::External(url))
                        .title("Axon · bad")
                        .inner_size(320.0, 200.0)
                        .build();
            }
            let state = app.state::<AppState>();
            // Tauri 自带的 asset 协议（tauri://localhost）与 IPC 同源，ES module 能加载；
            // 自定义 axon:// 在 WebKitGTK 下不加载 module 脚本，只作为兜底。
            // 验证台等场景用 AXON_PAGE 指定页面并走宿主自己的 axon://（服务 AXON_WEB_ROOT）；
            // 常规应用走 Tauri 自带 asset 协议（ES module 需要它）。
            let url = if std::env::var_os("AXON_PAGE").is_some() {
                page_url()
            } else {
                #[cfg(windows)]
                {
                    "http://tauri.localhost/index.html".to_string()
                }
                #[cfg(not(windows))]
                {
                    "tauri://localhost/index.html".to_string()
                }
            };
            let target: tauri::Url = url.parse().expect("合法 URL");
            for (l, window) in app.webview_windows() {
                // bad 窗必须留在自己的 404 URL 上，不能被统一导航成主页面。
                if l == "bad" {
                    continue;
                }
                // 已经在目标地址上就不要再 navigate：WebView2 对同 URL 导航会再触发一次
                // on_page_load(Finished)（同一文档），验收脚本因此被注入两遍。
                if window
                    .url()
                    .map(|current| current == target)
                    .unwrap_or(false)
                {
                    continue;
                }
                let _ = window.navigate(target.clone());
            }
            for (label, window) in app.webview_windows() {
                state.cross.register_window(&label, window.clone());
                let env = serde_json::json!({
                    "web_name": label,
                    "host": "tauri",
                    "protocol_version": 2,
                    "caps": caps.clone(),
                    "supports_codec": codec_on(),
                    "supports_codec_ret": codec_on(),
                });
                let verify_flag = if std::env::var("AXON_VERIFY").as_deref() == Ok("1") {
                    "true"
                } else {
                    "false"
                };
                let _ = window.eval(format!(
                    "window.__axonHostEnv = {env}; window.__AXON_VERIFY = {verify_flag};"
                ));
                if label == main_label {
                    let pusher_window = window.clone();
                    axon_controller::js::install(move |json: &str| {
                        let literal = serde_json::to_string(json).unwrap_or_else(|_| "\"\"".into());
                        let _ = pusher_window.eval(format!(
                            "window.__axonInbound && window.__axonInbound({literal})"
                        ));
                    });
                }
            }
            Ok(())
        })
        .on_window_event(|window, event| {
            if let tauri::WindowEvent::Destroyed = event {
                let cross = Arc::clone(&window.app_handle().state::<AppState>().cross);
                cross.unregister_window(window.label());
            }
        })
}
