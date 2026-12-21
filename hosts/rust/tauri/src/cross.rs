//! 跨窗口路由：把 JS 的 `AxonCross` 请求落到宿主侧的窗口注册表上。
//!
//! 与 Python 的 `AxonCrossCallHandler` 同语义（windows / call / broadcast / emit），
//! 区别是这里直接 `eval` 目标窗口的 `__axonInbound`，回包走 `axon_return`。
//! 单窗口时 `windows()` 只返回自己，其余动作照常可用。

use std::collections::{HashMap, HashSet};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::mpsc::{self, Receiver, Sender};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use axon_controller::{protocol_error, InvokeError, Server};
use serde_json::{json, Map, Value};
use tauri::WebviewWindow;

pub struct Cross {
    windows: Mutex<HashMap<String, WebviewWindow>>,
    /// 已完成 `AxonInit()`（`AxonEnv.ready` 到达宿主）的窗口名；注销/开始加载时移除。
    ready: Mutex<HashSet<String>>,
    pending: Mutex<HashMap<String, Sender<Value>>>,
    seq: AtomicU64,
}

/// 未就绪窗口的统一错误文案（Python / pywebview / Tauri 三宿主同文）。
pub fn not_ready_message(web: &str) -> String {
    format!("窗口 `{web}` 还没有就绪（页面还没有完成 AxonInit）")
}

impl Default for Cross {
    fn default() -> Self {
        Self {
            windows: Mutex::new(HashMap::new()),
            ready: Mutex::new(HashSet::new()),
            pending: Mutex::new(HashMap::new()),
            seq: AtomicU64::new(1),
        }
    }
}

impl Cross {
    pub fn register_window(&self, label: &str, window: WebviewWindow) {
        if let Ok(mut map) = self.windows.lock() {
            map.insert(label.to_string(), window);
        }
    }

    pub fn unregister_window(&self, label: &str) {
        if let Ok(mut map) = self.windows.lock() {
            map.remove(label);
        }
        self.mark_not_ready(label);
    }

    /// 页面完成 `AxonInit()`（`AxonEnv.ready` 到达宿主）→ 可以收发跨窗口调用。
    pub fn mark_ready(&self, label: &str) {
        if let Ok(mut set) = self.ready.lock() {
            set.insert(label.to_string());
        }
    }

    /// 页面开始加载/重载、窗口销毁：回到未就绪。
    pub fn mark_not_ready(&self, label: &str) {
        if let Ok(mut set) = self.ready.lock() {
            set.remove(label);
        }
    }

    pub fn is_ready(&self, label: &str) -> bool {
        self.ready
            .lock()
            .map(|set| set.contains(label))
            .unwrap_or(false)
    }

    pub fn labels(&self) -> Vec<String> {
        let mut labels: Vec<String> = self
            .windows
            .lock()
            .map(|map| map.keys().cloned().collect())
            .unwrap_or_default();
        labels.sort();
        labels
    }

    pub fn window(&self, label: &str) -> Option<WebviewWindow> {
        self.windows
            .lock()
            .ok()
            .and_then(|map| map.get(label).cloned())
    }

    /// 前端回包先到这里：命中跨窗口等待表就唤醒，否则仍归 `js::call`。
    pub fn resolve_return(&self, raw: &str) -> bool {
        let Ok(value) = serde_json::from_str::<Value>(raw) else {
            return false;
        };
        let Some(call_id) = value.get("call_id").and_then(Value::as_str) else {
            return false;
        };
        let sender = self
            .pending
            .lock()
            .ok()
            .and_then(|mut map| map.remove(call_id));
        let Some(sender) = sender else {
            return false;
        };
        let _ = sender.send(value);
        true
    }

    #[allow(clippy::too_many_arguments)]
    fn send_inbound(
        &self,
        window: &WebviewWindow,
        kind: &str,
        controller: &str,
        prop: &str,
        args: &[Value],
        kwargs: &Map<String, Value>,
        timeout: Duration,
    ) -> Result<Value, String> {
        let label = window.label();
        if !self.is_ready(label) {
            return Err(format!("window_not_ready:{label}"));
        }
        let call_id = format!("cross-{}", self.seq.fetch_add(1, Ordering::Relaxed));
        let (tx, rx): (Sender<Value>, Receiver<Value>) = mpsc::channel();
        if let Ok(mut map) = self.pending.lock() {
            map.insert(call_id.clone(), tx);
        }
        let payload = json!({
            "call_id": call_id,
            "controller_id": controller,
            "type": kind,
            "prop": prop,
            "args": args,
            "kwargs": kwargs,
        });
        let literal = serde_json::to_string(&payload.to_string()).unwrap_or_else(|_| "\"\"".into());
        let script = format!("window.__axonInbound && window.__axonInbound({literal})");
        crate::runtime::eval_js(window, &script);
        match rx.recv_timeout(timeout) {
            Ok(reply) => {
                let state = reply
                    .get("state")
                    .and_then(Value::as_str)
                    .unwrap_or("reject");
                let data = reply.get("data").cloned().unwrap_or(Value::Null);
                if state == "resolve" {
                    Ok(data)
                } else {
                    Err(data.as_str().unwrap_or("远程调用失败").to_string())
                }
            }
            Err(_) => {
                if let Ok(mut map) = self.pending.lock() {
                    map.remove(&call_id);
                }
                Err(format!("{controller}.{prop} 在 {timeout:?} 内没有回包"))
            }
        }
    }

    /// 调某个窗口里的 JS 控制器（宿主侧用；`unknown_window:<web>` 由调用方翻译）。
    pub fn call_window(
        &self,
        web: &str,
        controller: &str,
        func: &str,
        args: &[Value],
        kwargs: &Map<String, Value>,
        timeout: Duration,
    ) -> Result<Value, String> {
        let Some(window) = self.window(web) else {
            return Err(format!("unknown_window:{web}"));
        };
        self.send_inbound(&window, "call", controller, func, args, kwargs, timeout)
    }

    /// 读 JS 控制器的一个属性（`type: "get"`）。
    pub fn get_window(
        &self,
        web: &str,
        controller: &str,
        prop: &str,
        timeout: Duration,
    ) -> Result<Value, String> {
        let Some(window) = self.window(web) else {
            return Err(format!("unknown_window:{web}"));
        };
        self.send_inbound(&window, "get", controller, prop, &[], &Map::new(), timeout)
    }

    /// 写 JS 控制器的一个属性（`type: "set"`）。
    pub fn set_window(
        &self,
        web: &str,
        controller: &str,
        prop: &str,
        value: &Value,
        timeout: Duration,
    ) -> Result<Value, String> {
        let Some(window) = self.window(web) else {
            return Err(format!("unknown_window:{web}"));
        };
        self.send_inbound(
            &window,
            "set",
            controller,
            prop,
            std::slice::from_ref(value),
            &Map::new(),
            timeout,
        )
    }

    /// 给全部窗口广播一个 JS 控制器调用，返回逐窗口结果（与 onCall 的 broadcast 同形）。
    pub fn broadcast_all(
        &self,
        controller: &str,
        func: &str,
        args: &[Value],
        kwargs: &Map<String, Value>,
        exclude: &[String],
        timeout: Duration,
    ) -> Vec<Value> {
        let mut results = Vec::new();
        for web in self.labels() {
            if exclude.iter().any(|skip| skip == &web) {
                continue;
            }
            let Some(window) = self.window(&web) else {
                continue;
            };
            if !self.is_ready(&web) {
                results.push(json!({
                    "web": web,
                    "ok": false,
                    "error": format!("AxonWindowNotReadyError: {}", not_ready_message(&web)),
                }));
                continue;
            }
            match self.send_inbound(&window, "call", controller, func, args, kwargs, timeout) {
                Ok(value) => results.push(json!({"web": web, "ok": true, "value": value})),
                Err(message) => results.push(json!({"web": web, "ok": false, "error": message})),
            }
        }
        results
    }

    /// 给所有窗口发事件（可排除若干），返回送达窗口数。
    pub fn emit_all(
        &self,
        event: &str,
        extra: &[Value],
        exclude: &[String],
        timeout: Duration,
    ) -> usize {
        let mut args = vec![Value::String(event.to_string())];
        args.extend_from_slice(extra);
        let mut count = 0;
        for web in self.labels() {
            if exclude.iter().any(|skip| skip == &web) {
                continue;
            }
            let Some(window) = self.window(&web) else {
                continue;
            };
            if self
                .send_inbound(
                    &window,
                    "call",
                    "AxonEvent",
                    "dispatchEvent",
                    &args,
                    &Map::new(),
                    timeout,
                )
                .is_ok()
            {
                count += 1;
            }
        }
        count
    }

    /// 只给一个窗口发事件。
    pub fn emit_to(
        &self,
        web: &str,
        event: &str,
        extra: &[Value],
        timeout: Duration,
    ) -> Result<Value, String> {
        let Some(window) = self.window(web) else {
            return Err(format!("unknown_window:{web}"));
        };
        let mut args = vec![Value::String(event.to_string())];
        args.extend_from_slice(extra);
        self.send_inbound(
            &window,
            "call",
            "AxonEvent",
            "dispatchEvent",
            &args,
            &Map::new(),
            timeout,
        )
    }

    fn handle(self: &Arc<Self>, data: &Value) -> Result<Value, InvokeError> {
        let action = data.get("action").and_then(Value::as_str).unwrap_or("call");
        let timeout = Duration::from_millis(
            data.get("timeout")
                .and_then(Value::as_f64)
                .map(|ms| ms.max(0.0) as u64)
                .unwrap_or(10_000),
        );
        match action {
            "windows" => Ok(json!(self.labels())),
            "call" => {
                let web = data.get("web_name").and_then(Value::as_str).unwrap_or("");
                let Some(window) = self.window(web) else {
                    return Err(InvokeError::new(
                        "AxonNotConnectedError",
                        format!("web `{web}` not found"),
                    ));
                };
                let controller = data
                    .get("controller_id")
                    .and_then(Value::as_str)
                    .unwrap_or("");
                let func = data.get("func").and_then(Value::as_str).unwrap_or("");
                let args = data
                    .get("args")
                    .and_then(Value::as_array)
                    .cloned()
                    .unwrap_or_default();
                let kwargs = data
                    .get("kwargs")
                    .and_then(Value::as_object)
                    .cloned()
                    .unwrap_or_default();
                match self.send_inbound(&window, "call", controller, func, &args, &kwargs, timeout)
                {
                    Ok(value) => Ok(value),
                    Err(message) => {
                        let target = window.label();
                        if message.starts_with("window_not_ready:") {
                            Err(InvokeError::new(
                                "AxonWindowNotReadyError",
                                not_ready_message(target),
                            ))
                        } else {
                            Err(protocol_error("cross_call_failed", &message))
                        }
                    }
                }
            }
            "broadcast" => {
                let controller = data
                    .get("controller_id")
                    .and_then(Value::as_str)
                    .unwrap_or("");
                let func = data.get("func").and_then(Value::as_str).unwrap_or("");
                let args = data
                    .get("args")
                    .and_then(Value::as_array)
                    .cloned()
                    .unwrap_or_default();
                let kwargs = data
                    .get("kwargs")
                    .and_then(Value::as_object)
                    .cloned()
                    .unwrap_or_default();
                let exclude: Vec<String> = data
                    .get("exclude")
                    .and_then(Value::as_array)
                    .map(|items| {
                        items
                            .iter()
                            .filter_map(|v| v.as_str().map(String::from))
                            .collect()
                    })
                    .unwrap_or_default();
                Ok(Value::Array(self.broadcast_all(
                    controller, func, &args, &kwargs, &exclude, timeout,
                )))
            }
            "emit" => {
                let event = data.get("type").and_then(Value::as_str).unwrap_or("");
                let extra = data
                    .get("args")
                    .and_then(Value::as_array)
                    .cloned()
                    .unwrap_or_default();
                Ok(json!({ "count": self.emit_all(event, &extra, &[], timeout) }))
            }
            other => Err(protocol_error("unknown_action", other)),
        }
    }
}

/// 把 `Cross` 暴露成宿主里的一个控制器：JS 的 `AxonCross` 打到 `AxonCrossCallHandler.onCall`。
pub struct CrossServer(pub Arc<Cross>);

impl Server for CrossServer {
    fn name(&self) -> &'static str {
        "AxonCrossCallHandler"
    }

    fn methods(&self) -> Vec<&'static str> {
        vec!["onCall"]
    }

    fn props(&self) -> Vec<&'static str> {
        Vec::new()
    }

    fn call(
        &mut self,
        method: &str,
        args: &[Value],
        _kwargs: &Map<String, Value>,
    ) -> Result<Value, InvokeError> {
        if method != "onCall" {
            return Err(protocol_error("unknown_method", method));
        }
        let data = args.first().cloned().unwrap_or(Value::Null);
        self.0.handle(&data)
    }

    fn get(&self, name: &str) -> Result<Value, InvokeError> {
        Err(protocol_error("unknown_property", name))
    }

    fn set(&mut self, name: &str, _value: &Value) -> Result<Value, InvokeError> {
        Err(protocol_error("unknown_property", name))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn unknown_window_is_not_connected() {
        let cross = Arc::new(Cross::default());
        let err = cross
            .handle(&json!({ "action": "call", "web_name": "nope" }))
            .unwrap_err();
        assert_eq!(err.type_name, "AxonNotConnectedError");
        assert_eq!(err.message, "web `nope` not found");
    }

    #[test]
    fn readiness_follows_lifecycle() {
        let cross = Cross::default();
        assert!(!cross.is_ready("main"));
        cross.mark_ready("main");
        assert!(cross.is_ready("main"));
        // 页面开始加载/重载：回到未就绪
        cross.mark_not_ready("main");
        assert!(!cross.is_ready("main"));
        cross.mark_ready("main");
        // 窗口注销：一并清掉就绪标记
        cross.unregister_window("main");
        assert!(!cross.is_ready("main"));
    }

    #[test]
    fn not_ready_message_is_stable() {
        assert_eq!(
            not_ready_message("charts"),
            "窗口 `charts` 还没有就绪（页面还没有完成 AxonInit）"
        );
    }
}
