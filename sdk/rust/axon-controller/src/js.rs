//! Rust 控制器 → 前端 的调用桥。
//!
//! 宿主（Tauri / 其它）在启动时 `install` 一个推送函数：它把一条 JSON 请求塞给
//! 页面（Tauri 里是 `eval("window.__axonInbound(json)")`）。前端执行完把
//! `{call_id, state, data}` 交回来，宿主调 `resolve_return` 唤醒等待中的线程。
//!
//! 与 stdio 控制器无关：没装桥时 `call` 直接报错，不阻塞。

use std::collections::HashMap;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{mpsc, Arc, Mutex, OnceLock};
use std::time::Duration;

use serde_json::{json, Map, Value};

type Sender = mpsc::Sender<Result<Value, String>>;

struct Bridge {
    pusher: Box<dyn Fn(&str) + Send + Sync>,
    pending: Mutex<HashMap<String, Sender>>,
    seq: AtomicU64,
}

static BRIDGE: OnceLock<Arc<Bridge>> = OnceLock::new();

/// 安装推送函数（宿主启动时调一次；重复安装忽略后一次）。
pub fn install(pusher: impl Fn(&str) + Send + Sync + 'static) {
    let _ = BRIDGE.set(Arc::new(Bridge {
        pusher: Box::new(pusher),
        pending: Mutex::new(HashMap::new()),
        seq: AtomicU64::new(1),
    }));
}

/// 调前端对象上的一个方法，阻塞到回包或超时。
pub fn call(
    controller_id: &str,
    prop: &str,
    args: Vec<Value>,
    timeout_ms: u64,
) -> Result<Value, String> {
    let Some(bridge) = BRIDGE.get() else {
        return Err("JS 桥未安装（宿主没有调 install）".into());
    };
    let call_id = format!("js-{}", bridge.seq.fetch_add(1, Ordering::Relaxed));
    let (tx, rx) = mpsc::channel();
    if let Ok(mut pending) = bridge.pending.lock() {
        pending.insert(call_id.clone(), tx);
    }
    let request = json!({
        "call_id": call_id,
        "controller_id": controller_id,
        "type": "call",
        "prop": prop,
        "args": args,
        "kwargs": {},
    });
    (bridge.pusher)(&serde_json::to_string(&request).unwrap_or_default());
    match rx.recv_timeout(Duration::from_millis(timeout_ms)) {
        Ok(result) => result,
        Err(_) => {
            if let Ok(mut pending) = bridge.pending.lock() {
                pending.remove(&call_id);
            }
            Err(format!(
                "前端 {controller_id}.{prop} 在 {timeout_ms}ms 内没有回包"
            ))
        }
    }
}

/// 读前端对象属性。`type: "get"`。
pub fn get(controller_id: &str, prop: &str, timeout_ms: u64) -> Result<Value, String> {
    request(
        controller_id,
        "get",
        prop,
        Vec::new(),
        Map::new(),
        timeout_ms,
    )
}

/// 写前端对象属性。`type: "set"`。
pub fn set(
    controller_id: &str,
    prop: &str,
    value: Value,
    timeout_ms: u64,
) -> Result<Value, String> {
    request(
        controller_id,
        "set",
        prop,
        vec![value],
        Map::new(),
        timeout_ms,
    )
}

/// 带 kwargs 的调用（前端约定：非空 kwargs 作为最后一个对象参数）。
pub fn call_with_kwargs(
    controller_id: &str,
    prop: &str,
    args: Vec<Value>,
    kwargs: Map<String, Value>,
    timeout_ms: u64,
) -> Result<Value, String> {
    request(controller_id, "call", prop, args, kwargs, timeout_ms)
}

fn request(
    controller_id: &str,
    kind: &str,
    prop: &str,
    args: Vec<Value>,
    kwargs: Map<String, Value>,
    timeout_ms: u64,
) -> Result<Value, String> {
    let Some(bridge) = BRIDGE.get() else {
        return Err("JS 桥未安装（宿主没有调 install）".into());
    };
    let call_id = format!("js-{}", bridge.seq.fetch_add(1, Ordering::Relaxed));
    let (tx, rx) = mpsc::channel();
    if let Ok(mut pending) = bridge.pending.lock() {
        pending.insert(call_id.clone(), tx);
    }
    let request = json!({
        "call_id": call_id,
        "controller_id": controller_id,
        "type": kind,
        "prop": prop,
        "args": args,
        "kwargs": kwargs,
    });
    (bridge.pusher)(&serde_json::to_string(&request).unwrap_or_default());
    match rx.recv_timeout(Duration::from_millis(timeout_ms)) {
        Ok(result) => result,
        Err(_) => {
            if let Ok(mut pending) = bridge.pending.lock() {
                pending.remove(&call_id);
            }
            Err(format!(
                "前端 {controller_id}.{prop} 在 {timeout_ms}ms 内没有回包"
            ))
        }
    }
}

/// 前端回包入口：`{call_id, state, data}`。返回是否认领了这条回包。
pub fn resolve_return(raw: &str) -> bool {
    let Ok(data) = serde_json::from_str::<Value>(raw) else {
        return false;
    };
    let Some(call_id) = data.get("call_id").and_then(Value::as_str) else {
        return false;
    };
    let Some(bridge) = BRIDGE.get() else {
        return false;
    };
    let sender = bridge
        .pending
        .lock()
        .ok()
        .and_then(|mut pending| pending.remove(call_id));
    let Some(sender) = sender else {
        return false;
    };
    let state = data
        .get("state")
        .and_then(Value::as_str)
        .unwrap_or("reject");
    let payload = data.get("data").cloned().unwrap_or(Value::Null);
    let result = if state == "resolve" {
        Ok(payload)
    } else {
        Err(payload
            .as_str()
            .map(str::to_string)
            .unwrap_or_else(|| payload.to_string()))
    };
    sender.send(result).is_ok()
}
