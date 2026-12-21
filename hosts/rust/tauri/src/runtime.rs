//! 宿主运行时服务：给 Rust 控制器用的窗口 / 跨窗口 / JS 调用 API。
//!
//! 与 JS 侧的 `AxonCross`、Python 侧的 `AxonCross` / `AxonGUI.windows()` 对齐。
//! 控制器方法运行在 `axon_handle` 的工作线程里，所以涉及窗口（Tauri/GTK）
//! 的操作要切回主线程（`run_on_main_thread`）；已经在主线程时直接执行。
//!
//! ```ignore
//! use axon_tauri_host::{runtime, store, events};
//!
//! let webs = runtime::windows();
//! runtime::open_window("charts", "demo/cross-window.html", "charts", 900.0, 620.0)?;
//! let value = runtime::call_js("charts", "DocsJS", "note", vec![json!("hi")], 5000)?;
//! store::write("docs-store", "k", json!("v"));
//! events::listen("demo:pong", |args| println!("{args:?}"));
//! ```

use std::sync::mpsc;
use std::sync::{Arc, OnceLock};
use std::thread::ThreadId;
use std::time::Duration;

use serde_json::{Map, Value};
use tauri::{AppHandle, Manager, WebviewUrl, WebviewWindow, WebviewWindowBuilder};

use crate::cross::Cross;

/// 把跨窗口路由的标记翻成宿主侧的中文错误（三宿主同文；与 Python 侧一致）。
fn translate_error(message: String) -> String {
    if let Some(web) = message.strip_prefix("unknown_window:") {
        format!("窗口 {web} 不存在")
    } else if let Some(web) = message.strip_prefix("window_not_ready:") {
        crate::cross::not_ready_message(web)
    } else {
        message
    }
}

struct Runtime {
    app: AppHandle,
    cross: Arc<Cross>,
    main_label: String,
    main_thread: ThreadId,
}

static RUNTIME: OnceLock<Runtime> = OnceLock::new();

pub(crate) fn init(app: AppHandle, cross: Arc<Cross>, main_label: String) {
    let _ = RUNTIME.set(Runtime {
        app,
        cross,
        main_label,
        main_thread: std::thread::current().id(),
    });
}

fn runtime() -> Result<&'static Runtime, String> {
    RUNTIME
        .get()
        .ok_or_else(|| "宿主运行时尚未初始化".to_string())
}

/// 主窗口的窗口名（默认取 tauri.conf 的第一个窗口，可用 `AXON_MAIN_LABEL` 覆盖，
/// 都没有时回退到 `main`）。
pub fn main_label() -> String {
    runtime()
        .map(|r| r.main_label.clone())
        .unwrap_or_else(|_| "main".into())
}

/// 当前线程是不是宿主主线程（UI 线程）。
pub fn is_main_thread() -> bool {
    runtime()
        .map(|r| r.main_thread == std::thread::current().id())
        .unwrap_or(false)
}

/// 在主线程上执行一段代码并等结果；已经在主线程时就地执行。
///
/// 窗口创建/关闭这类 Tauri API 在控制器线程里调用时需要它。
pub fn run_on_main_thread<T: Send + 'static>(f: impl FnOnce() -> T + Send + 'static) -> T {
    if is_main_thread() {
        return f();
    }
    let Ok(r) = runtime() else {
        return f();
    };
    let (tx, rx) = mpsc::channel();
    let _ = r.app.run_on_main_thread(move || {
        let _ = tx.send(f());
    });
    rx.recv().expect("主线程任务没有执行（宿主事件循环已退出）")
}

/// 把一段 JS 注入窗口。工作线程里调用会切回主线程——WebKitGTK 下从工作线程
/// 直接 eval 会偶发丢失。
pub fn eval_js(window: &WebviewWindow, script: &str) {
    if is_main_thread() || RUNTIME.get().is_none() {
        let _ = window.eval(script);
        return;
    }
    let app = window.app_handle().clone();
    let window = window.clone();
    let script = script.to_string();
    let _ = app.run_on_main_thread(move || {
        let _ = window.eval(&script);
    });
}

/// 现在活着的窗口名（排序，与 JS 的 `AxonCross.windows()` 同形）。
pub fn windows() -> Vec<String> {
    runtime().map(|r| r.cross.labels()).unwrap_or_default()
}

/// 窗口是否存在。
pub fn has_window(label: &str) -> bool {
    runtime()
        .map(|r| r.app.get_webview_window(label).is_some())
        .unwrap_or(false)
}

/// 新建窗口并加载应用内页面（相对 `frontendDist` 的路径，例如 `demo/cross-window.html`）。
pub fn open_window(
    label: &str,
    page: &str,
    title: &str,
    width: f64,
    height: f64,
) -> Result<(), String> {
    let r = runtime()?;
    let app = r.app.clone();
    let cross = Arc::clone(&r.cross);
    let label = label.to_string();
    let page = page.to_string();
    let title = title.to_string();
    run_on_main_thread(move || {
        if app.get_webview_window(&label).is_some() {
            return Err(format!("窗口 {label} 已存在"));
        }
        let window = WebviewWindowBuilder::new(&app, &label, WebviewUrl::App(page.into()))
            .title(title)
            .inner_size(width, height)
            .build()
            .map_err(|e| e.to_string())?;
        cross.register_window(&label, window.clone());
        let _ = window.show();
        Ok(())
    })
}

/// 关闭窗口（窗口不存在返回 `Ok(false)`）。注销立即生效，不等 Destroyed 事件。
pub fn close_window(label: &str) -> Result<bool, String> {
    let r = runtime()?;
    let app = r.app.clone();
    let cross = Arc::clone(&r.cross);
    let label = label.to_string();
    let closed = run_on_main_thread(move || -> Result<bool, String> {
        let Some(window) = app.get_webview_window(&label) else {
            return Ok(false);
        };
        window.close().map_err(|e| e.to_string())?;
        cross.unregister_window(&label);
        Ok(true)
    })?;
    Ok(closed)
}

/// 调某个窗口里的 JS 控制器方法，阻塞到回包或超时。
pub fn call_js(
    web: &str,
    controller: &str,
    func: &str,
    args: Vec<Value>,
    timeout_ms: u64,
) -> Result<Value, String> {
    let r = runtime()?;
    r.cross
        .call_window(
            web,
            controller,
            func,
            &args,
            &Map::new(),
            Duration::from_millis(timeout_ms),
        )
        .map_err(translate_error)
}

/// 带关键字参数的 JS 调用（与 `js::call_with_kwargs` 同形）。
pub fn call_js_with_kwargs(
    web: &str,
    controller: &str,
    func: &str,
    args: Vec<Value>,
    kwargs: Map<String, Value>,
    timeout_ms: u64,
) -> Result<Value, String> {
    let r = runtime()?;
    r.cross
        .call_window(
            web,
            controller,
            func,
            &args,
            &kwargs,
            Duration::from_millis(timeout_ms),
        )
        .map_err(translate_error)
}

/// 读某个窗口里 JS 控制器的一个属性（`type: "get"`）。
pub fn get_js(web: &str, controller: &str, prop: &str, timeout_ms: u64) -> Result<Value, String> {
    let r = runtime()?;
    r.cross
        .get_window(web, controller, prop, Duration::from_millis(timeout_ms))
        .map_err(translate_error)
}

/// 写某个窗口里 JS 控制器的一个属性（`type: "set"`）。
pub fn set_js(
    web: &str,
    controller: &str,
    prop: &str,
    value: Value,
    timeout_ms: u64,
) -> Result<Value, String> {
    let r = runtime()?;
    r.cross
        .set_window(
            web,
            controller,
            prop,
            &value,
            Duration::from_millis(timeout_ms),
        )
        .map_err(translate_error)
}

/// 给所有窗口（可排除若干）广播一个 JS 控制器调用，返回每个窗口的结果：
/// `[{web, ok, value|error}]`。
pub fn broadcast_js(
    controller: &str,
    func: &str,
    args: Vec<Value>,
    kwargs: Map<String, Value>,
    exclude: &[String],
    timeout_ms: u64,
) -> Vec<Value> {
    let Ok(r) = runtime() else {
        return Vec::new();
    };
    r.cross.broadcast_all(
        controller,
        func,
        &args,
        &kwargs,
        exclude,
        Duration::from_millis(timeout_ms),
    )
}

/// 给所有窗口发事件（`AxonEvent.addListener` 接收），返回送达窗口数。
pub fn emit(event: &str, args: &[Value], exclude: &[String]) -> usize {
    let Ok(r) = runtime() else {
        return 0;
    };
    r.cross
        .emit_all(event, args, exclude, Duration::from_millis(3000))
}

/// 只给一个窗口发事件，等它的回执。
pub fn emit_to(web: &str, event: &str, args: &[Value], timeout_ms: u64) -> Result<Value, String> {
    let r = runtime()?;
    r.cross
        .emit_to(web, event, args, Duration::from_millis(timeout_ms))
        .map_err(translate_error)
}

#[cfg(test)]
mod tests {
    use super::translate_error;

    #[test]
    fn translates_cross_markers() {
        assert_eq!(translate_error("unknown_window:x".into()), "窗口 x 不存在");
        assert_eq!(
            translate_error("window_not_ready:bad".into()),
            "窗口 `bad` 还没有就绪（页面还没有完成 AxonInit）"
        );
        assert_eq!(translate_error("other".into()), "other");
    }
}
