//! Axon 的 Tauri 2 宿主。
//!
//! 窗口由 Tauri（wry/WebKitGTK、WebView2、WKWebView）提供；页面通过
//! `axon://localhost/...` 加载，JS 调 `window.__TAURI__.core.invoke("axon_handle", {raw})`
//! 进入本进程的内核，回包用 `eval("window.__axonSignal('reply', …)")` 推回。
//!
//! 控制器用 `sdk/rust` 的 `#[axon::controller]` 写；宿主只负责窗口、协议与回推。

use std::path::PathBuf;

use axon_controller::Host;
use tauri::{Manager, WebviewWindow};

/// 示例控制器：真正使用时把它换成应用自己的控制器。
struct Greeter;

#[axon_controller::controller]
impl Greeter {
    #[axon]
    fn greet(&self) -> String {
        "你好，Tauri！这句话来自 Rust。".into()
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
fn axon_return(_raw: String) -> String {
    // Python → JS 调用（回程）留给下一步；MVP 先确认命令存在。
    "{}".into()
}

#[tauri::command]
fn axon_smoke_done(app: tauri::AppHandle, ok: bool, detail: String) {
    println!("SMOKE {} {}", if ok { "PASS" } else { "FAIL" }, detail);
    app.exit(if ok { 0 } else { 1 });
}

#[tauri::command]
fn axon_handle(window: WebviewWindow, host: tauri::State<'_, Host>, raw: String) -> String {
    let response: serde_json::Value =
        serde_json::from_str(&host.dispatch_line(&raw)).unwrap_or(serde_json::Value::Null);
    // 前端回包形状是数组 [call_id, "resolve"|"reject", data]（与 pywebview 一致）。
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
    // 协议是「异步回包」：命令本身只确认收到，结果走 __axonSignal。
    // 第二个参数是「JS 字符串字面量」：先把回包序列化成 JSON 文本，再把它当字符串序列化一次。
    let reply_text = serde_json::to_string(&reply).unwrap_or_else(|_| "[]".into());
    let script = format!(
        "window.__axonSignal && window.__axonSignal('reply', {})",
        serde_json::to_string(&reply_text).unwrap_or_else(|_| "\"[]\"".into())
    );
    let _ = window.eval(&script);
    "{}".into()
}

fn main() {
    let host = Host::new(vec![Box::new(Greeter)]).expect("控制器注册失败");
    tauri::Builder::default()
        .manage(host)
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
            axon_smoke_done
        ])
        .setup(|app| {
            // 页面先于本脚本加载：等它 ready 由 JS 里的轮询负责，这里只注入宿主环境。
            if let Some(window) = app.get_webview_window("main") {
                let env = serde_json::json!({
                    "web_name": "MainView",
                    "host": "tauri",
                    "protocol_version": 2,
                    "caps": [],
                    "supports_codec": false,
                    "supports_codec_ret": false,
                });
                let _ = window.eval(&format!("window.__axonHostEnv = {env}"));
            }
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("Tauri 启动失败");
}
