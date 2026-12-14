//! Axon 的 Tauri 2 宿主。
//!
//! 窗口由 Tauri（wry/WebKitGTK、WebView2、WKWebView）提供；页面通过
//! `axon://localhost/...` 加载，JS 调 `window.__TAURI__.core.invoke("axon_handle", {raw})`
//! 进入本进程的内核，回包用 `eval("window.__axonSignal('reply', …)")` 推回。
//!
//! 控制器用 `sdk/rust` 的 `#[axon::controller]` 写；宿主只负责窗口、协议与回推。

use std::path::PathBuf;
use std::sync::Arc;

use axon_controller::Host;

mod cross;
use cross::{Cross, CrossServer};
use tauri::{Manager, WebviewWindow};

/// 自定义协议在 Windows 上映射成 `http://<scheme>.localhost`，macOS/Linux 用 `scheme://localhost`。
#[cfg(windows)]
const PAGE_URL: &str = "http://axon.localhost/index.html";
#[cfg(not(windows))]
const PAGE_URL: &str = "axon://localhost/index.html";

/// 示例控制器：真正使用时把它换成应用自己的控制器。
struct Greeter;

#[axon_controller::controller]
impl Greeter {
    #[axon]
    fn greet(&self) -> String {
        "你好，Tauri！这句话来自 Rust。".into()
    }

    /// JS → Rust 的大字符串（前端压缩、宿主解压后原样返回）。
    #[axon]
    fn echo(&self, text: String) -> String {
        text
    }

    /// Rust → 前端的大字符串（宿主压缩、前端解压）。
    #[axon]
    fn blob(&self, size: u32) -> String {
        "x".repeat(size as usize)
    }

    /// 带 `__axon_gz` 键的用户数据必须原样往返（转义层）。
    #[axon]
    fn echo_obj(&self, value: serde_json::Value) -> serde_json::Value {
        value
    }

    /// Rust → 前端：调页面里注册的 `MyJs.ping`，把返回值带回来。
    #[axon]
    fn ping_js(&self) -> String {
        match axon_controller::js::call("MyJs", "ping", Vec::new(), 5000) {
            Ok(value) => value.as_str().unwrap_or("?").to_string(),
            Err(error) => format!("ERR {error}"),
        }
    }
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

#[tauri::command]
fn axon_handle(window: WebviewWindow, state: tauri::State<'_, AppState>, raw: String) -> String {
    // 分派放到工作线程：控制器里可能反过来等前端（`js::call`），
    // 若在 IPC 线程上阻塞，`axon_return` 会排在后面，直到超时才被处理。
    let host = Arc::clone(&state.host);
    std::thread::spawn(move || {
        let response: serde_json::Value =
            serde_json::from_str(&host.dispatch_line(&raw)).unwrap_or(serde_json::Value::Null);
        let id = response
            .get("id")
            .cloned()
            .unwrap_or(serde_json::Value::Null);
        let reply = if response
            .get("ok")
            .and_then(|ok| ok.as_bool())
            .unwrap_or(false)
        {
            serde_json::json!([
                id,
                "resolve",
                response
                    .get("value")
                    .cloned()
                    .unwrap_or(serde_json::Value::Null)
            ])
        } else {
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
        };
        let reply_text = serde_json::to_string(&reply).unwrap_or_else(|_| "[]".into());
        let script = format!(
            "window.__axonSignal && window.__axonSignal('reply', {})",
            serde_json::to_string(&reply_text).unwrap_or_else(|_| "\"[]\"".into())
        );
        let _ = window.eval(&script);
    });
    "{}".into()
}

struct AppState {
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
    Ok(serde_json::json!({
        "visible": window.is_visible().map_err(err)?,
        "maximized": window.is_maximized().map_err(err)?,
        "fullscreen": window.is_fullscreen().map_err(err)?,
        "focused": window.is_focused().map_err(err)?,
    }))
}

fn main() {
    let cross = Arc::new(Cross::default());
    let host = Arc::new(
        Host::with_codec(
            vec![Box::new(Greeter), Box::new(CrossServer(Arc::clone(&cross)))],
            true,
        )
        .expect("控制器注册失败"),
    );
    tauri::Builder::default()
        .manage(AppState {
            host,
            cross: Arc::clone(&cross),
        })
        .register_uri_scheme_protocol("axon", |_app, request| {
            let path = request.uri().path().trim_start_matches('/');
            let path = if path.is_empty() { "index.html" } else { path };
            let Some(body) = serve_file(std::path::Path::new(path)) else {
                return tauri::http::Response::builder()
                    .status(404)
                    .body(b"not found".to_vec())
                    .unwrap();
            };
            let mime = mime(std::path::Path::new(path));
            tauri::http::Response::builder()
                .header("content-type", mime)
                .body(body)
                .unwrap()
        })
        .invoke_handler(tauri::generate_handler![
            axon_handle,
            axon_return,
            axon_smoke_done,
            axon_window_control,
            axon_window_state
        ])
        .setup(|app| {
            // 托盘：失败（无 appindicator 的 Linux 容器）不致命，caps 里不声明。
            let tray_ok = tauri::tray::TrayIconBuilder::new()
                .icon(tauri::image::Image::new_owned(
                    vec![0u8; 16 * 16 * 4],
                    16,
                    16,
                ))
                .build(app)
                .is_ok();
            let caps = if tray_ok {
                vec!["codec", "window.control", "tray"]
            } else {
                vec!["codec", "window.control"]
            };
            // 冒烟/演示要第二个窗口时由环境变量打开；默认单窗口。
            if std::env::var("AXON_TAURI_SECOND").as_deref() == Ok("1") {
                let url = PAGE_URL.parse().expect("合法 URL");
                let _ = tauri::WebviewWindowBuilder::new(
                    app,
                    "second",
                    tauri::WebviewUrl::External(url),
                )
                .title("Axon · second")
                .inner_size(420.0, 260.0)
                .build();
            }
            let state = app.state::<AppState>();
            for (label, window) in app.webview_windows() {
                state.cross.register_window(&label, window.clone());
                let env = serde_json::json!({
                    "web_name": label,
                    "host": "tauri",
                    "protocol_version": 2,
                    "caps": caps.clone(),
                    "supports_codec": true,
                    "supports_codec_ret": true,
                });
                let _ = window.eval(&format!("window.__axonHostEnv = {env}"));
                if label == "main" {
                    let pusher_window = window.clone();
                    axon_controller::js::install(move |json: &str| {
                        let literal = serde_json::to_string(json).unwrap_or_else(|_| "\"\"".into());
                        let _ = pusher_window.eval(&format!(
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
        .run(tauri::generate_context!())
        .expect("Tauri 启动失败");
}
