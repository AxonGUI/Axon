//! 跨窗口路由：把 JS 的 `AxonCross` 请求落到宿主侧的窗口注册表上。
//!
//! 与 Python 的 `AxonCrossCallHandler` 同语义（windows / call / broadcast / emit），
//! 区别是这里直接 `eval` 目标窗口的 `__axonInbound`，回包走 `axon_return`。
//! 单窗口时 `windows()` 只返回自己，其余动作照常可用。

use std::collections::HashMap;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::mpsc::{self, Receiver, Sender};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use axon_controller::{protocol_error, InvokeError, Server};
use serde_json::{json, Map, Value};
use tauri::WebviewWindow;

pub struct Cross {
    windows: Mutex<HashMap<String, WebviewWindow>>,
    pending: Mutex<HashMap<String, Sender<Value>>>,
    seq: AtomicU64,
}

impl Default for Cross {
    fn default() -> Self {
        Self {
            windows: Mutex::new(HashMap::new()),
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
    }

    fn labels(&self) -> Vec<String> {
        let mut labels: Vec<String> = self
            .windows
            .lock()
            .map(|map| map.keys().cloned().collect())
            .unwrap_or_default();
        labels.sort();
        labels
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

    fn send_inbound(
        &self,
        window: &WebviewWindow,
        controller: &str,
        func: &str,
        args: &[Value],
        kwargs: &Map<String, Value>,
        timeout: Duration,
    ) -> Result<Value, String> {
        let call_id = format!("cross-{}", self.seq.fetch_add(1, Ordering::Relaxed));
        let (tx, rx): (Sender<Value>, Receiver<Value>) = mpsc::channel();
        if let Ok(mut map) = self.pending.lock() {
            map.insert(call_id.clone(), tx);
        }
        let payload = json!({
            "call_id": call_id,
            "controller_id": controller,
            "type": "call",
            "prop": func,
            "args": args,
            "kwargs": kwargs,
        });
        let literal = serde_json::to_string(&payload.to_string()).unwrap_or_else(|_| "\"\"".into());
        let script = format!("window.__axonInbound && window.__axonInbound({literal})");
        if let Err(error) = window.eval(&script) {
            if let Ok(mut map) = self.pending.lock() {
                map.remove(&call_id);
            }
            return Err(format!("eval 失败: {error}"));
        }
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
                Err(format!("{controller}.{func} 在 {timeout:?} 内没有回包"))
            }
        }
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
                let Some(window) = self.windows.lock().ok().and_then(|m| m.get(web).cloned())
                else {
                    return Err(protocol_error("unknown_window", web));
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
                self.send_inbound(&window, controller, func, &args, &kwargs, timeout)
                    .map_err(|message| protocol_error("cross_call_failed", &message))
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
                let mut results = Vec::new();
                for web in self.labels() {
                    if exclude.iter().any(|skip| skip == &web) {
                        continue;
                    }
                    let Some(window) = self.windows.lock().ok().and_then(|m| m.get(&web).cloned())
                    else {
                        continue;
                    };
                    match self.send_inbound(&window, controller, func, &args, &kwargs, timeout) {
                        Ok(value) => results.push(json!({"web": web, "ok": true, "value": value})),
                        Err(message) => {
                            results.push(json!({"web": web, "ok": false, "error": message}))
                        }
                    }
                }
                Ok(Value::Array(results))
            }
            "emit" => {
                let event = data.get("type").and_then(Value::as_str).unwrap_or("");
                let extra = data
                    .get("args")
                    .and_then(Value::as_array)
                    .cloned()
                    .unwrap_or_default();
                let mut args = vec![Value::String(event.to_string())];
                args.extend(extra);
                let mut count = 0;
                for web in self.labels() {
                    let Some(window) = self.windows.lock().ok().and_then(|m| m.get(&web).cloned())
                    else {
                        continue;
                    };
                    if self
                        .send_inbound(
                            &window,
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
                Ok(json!({ "count": count }))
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
