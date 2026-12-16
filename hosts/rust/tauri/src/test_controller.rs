//! 验证台用的 TestController（Tauri/Rust 宿主）。
//!
//! 与 `core-py/tests/controllers.py` 的方法面保持一致；Rust 内核还没有的语义
//! （store / asset / 宿主调 JS / 事件总线）在页面侧按前缀记 skip，不假装通过。

use axon_controller as axon;
use serde_json::{json, Value};
use std::sync::OnceLock;

const GZ_THRESHOLD: usize = 256 * 1024;
const TRAP_GZ_B64: &str = "H4sIAAAAAAACAwtx9A1wDXJ10XWK1HUNdnYMcAUAxb5bIxIAAAA=";

/// store 同步管理器的空实现：编写台门控了 store/*，但 JS 建 store 时会无条件发
/// createStore；没有这个控制器就会在 js/error 里留下一条 rejection。
#[allow(non_camel_case_types)]
pub struct PYAxonStoreSyncManager;

#[axon::controller]
impl PYAxonStoreSyncManager {
    #[axon]
    #[axon(name = "createStore")]
    fn create_store(&self, _id: String, _web: String) {}

    #[axon]
    #[axon(name = "deleteStore")]
    fn delete_store(&self, _id: String, _web: String) {}
}

pub struct TestController {
    counter: i64,
}

impl Default for TestController {
    fn default() -> Self {
        Self { counter: 0 }
    }
}

static STORES: OnceLock<
    std::sync::Mutex<
        std::collections::HashMap<String, std::collections::HashMap<String, serde_json::Value>>,
    >,
> = OnceLock::new();
static STORE_PENDING: OnceLock<std::sync::Mutex<Vec<serde_json::Value>>> = OnceLock::new();
static PONG_LOG: OnceLock<std::sync::Mutex<Vec<serde_json::Value>>> = OnceLock::new();

/// 前端握手时声明的「我也会解压」（对应 Python 宿主的 `_js_codec`）。
/// 由宿主处理 `AxonEnv.codec` 请求时设置；测试控制器读它。
static JS_CODEC: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);

pub fn set_js_codec(enabled: bool) {
    JS_CODEC.store(enabled, std::sync::atomic::Ordering::SeqCst);
}

/// 宿主侧事件总线：JS 的 `AxonEvent.dispatchPYEvent` 与 `TestController.get_pong_log`
/// 必须看到同一份记录（验证台只断言 `pong`）。
#[derive(Default)]
pub struct AxonEvent;

impl AxonEvent {
    fn dispatch_event(&self, event_type: &str, args: &[serde_json::Value]) {
        if event_type == "pong" {
            let mut log = PONG_LOG
                .get_or_init(|| std::sync::Mutex::new(Vec::new()))
                .lock()
                .unwrap();
            log.push(serde_json::Value::Array(args.to_vec()));
        }
    }
}

// 事件是可变参数（`dispatch_event("pong", 1, 2)`），宏按固定参数展开不了，手写 Server。
impl axon_controller::Server for AxonEvent {
    fn name(&self) -> &'static str {
        "AxonEvent"
    }
    fn methods(&self) -> Vec<&'static str> {
        vec!["dispatch_event", "dispatchEvent"]
    }
    fn props(&self) -> Vec<&'static str> {
        Vec::new()
    }
    fn call(
        &mut self,
        method: &str,
        args: &[serde_json::Value],
        _kwargs: &serde_json::Map<String, serde_json::Value>,
    ) -> Result<serde_json::Value, axon_controller::InvokeError> {
        let event_type = args
            .first()
            .and_then(|v| v.as_str())
            .ok_or_else(|| axon_controller::protocol_error("argument_missing", "type"))?;
        if method == "dispatch_event" || method == "dispatchEvent" {
            self.dispatch_event(event_type, args.get(1..).unwrap_or(&[]));
            return Ok(serde_json::Value::Null);
        }
        Err(axon_controller::protocol_error("method_not_found", method))
    }
    fn get(&self, _name: &str) -> Result<serde_json::Value, axon_controller::InvokeError> {
        Err(axon_controller::protocol_error("prop_not_found", _name))
    }
    fn set(
        &mut self,
        _name: &str,
        _value: &serde_json::Value,
    ) -> Result<serde_json::Value, axon_controller::InvokeError> {
        Err(axon_controller::protocol_error("prop_not_found", _name))
    }
}

fn stores() -> &'static std::sync::Mutex<
    std::collections::HashMap<String, std::collections::HashMap<String, serde_json::Value>>,
> {
    STORES.get_or_init(|| std::sync::Mutex::new(std::collections::HashMap::new()))
}

/// 与 JS 的 `__AxonStore_teststore__` 共用同一份存储。
pub fn store_read_value(id: &str, key: &str) -> serde_json::Value {
    stores()
        .lock()
        .unwrap()
        .get(id)
        .and_then(|store| store.get(key))
        .cloned()
        .unwrap_or(serde_json::Value::Null)
}

/// 写入后挂一条 `setFromPeer` 入站调用，由宿主推给窗口。
pub fn store_write_value(id: &str, key: &str, value: serde_json::Value) {
    stores()
        .lock()
        .unwrap()
        .entry(id.to_string())
        .or_default()
        .insert(key.to_string(), value.clone());
    let call = serde_json::json!({
        "type": "call",
        "controller_id": format!("__AxonStore_{id}__"),
        "prop": "setFromPeer",
        "args": [key, value],
    });
    STORE_PENDING
        .get_or_init(|| std::sync::Mutex::new(Vec::new()))
        .lock()
        .unwrap()
        .push(call);
}

pub fn take_store_inbound() -> Vec<serde_json::Value> {
    STORE_PENDING
        .get_or_init(|| std::sync::Mutex::new(Vec::new()))
        .lock()
        .unwrap()
        .drain(..)
        .collect()
}

fn hook(
    method: &str,
    args: Vec<serde_json::Value>,
) -> Result<serde_json::Value, axon_controller::InvokeError> {
    axon_controller::js::call("JSBridge", method, args, 5000).map_err(hook_error)
}

fn hook_error(error: String) -> axon_controller::InvokeError {
    axon_controller::InvokeError::new("AxonInvokeError", error)
}

#[axon::controller]
impl TestController {
    #[axon]
    fn dispatch_ping(&self, msg: String) -> bool {
        let call = serde_json::json!({
            "type": "call",
            "controller_id": "AxonEvent",
            "prop": "dispatchEvent",
            "args": ["ping", msg],
        });
        STORE_PENDING
            .get_or_init(|| std::sync::Mutex::new(Vec::new()))
            .lock()
            .unwrap()
            .push(call);
        true
    }

    #[axon]
    fn get_pong_log(&self) -> serde_json::Value {
        serde_json::Value::Array(
            PONG_LOG
                .get_or_init(|| std::sync::Mutex::new(Vec::new()))
                .lock()
                .unwrap()
                .clone(),
        )
    }

    #[axon]
    fn store_read(&self, key: String) -> serde_json::Value {
        store_read_value("teststore", &key)
    }

    #[axon]
    fn store_write(&self, key: String, value: serde_json::Value) -> bool {
        store_write_value("teststore", &key, value);
        true
    }

    #[axon]
    fn add(&self, a: i64, b: i64) -> i64 {
        a + b
    }

    #[axon]
    fn with_kwargs(&self, a: i64, b: i64) -> i64 {
        a + b
    }

    #[axon]
    fn async_echo(&self, s: String) -> String {
        format!("{s}:async")
    }

    #[axon]
    fn sleep(&self, ms: u64) -> String {
        std::thread::sleep(std::time::Duration::from_millis(ms));
        "done".into()
    }

    #[axon]
    fn asset_image(&self) -> String {
        use base64::Engine;
        let bytes = base64::engine::general_purpose::STANDARD
            .decode(crate::assets::TINY_PNG_B64)
            .unwrap_or_default();
        crate::assets::from_bytes(bytes, "chart.png")
    }

    #[axon]
    fn asset_blob(&self, size: usize) -> String {
        let data: Vec<u8> = (0..size).map(|i| ((i * 7) % 251) as u8).collect();
        crate::assets::from_bytes(data, "blob.bin")
    }

    #[axon]
    fn asset_text_file(&self) -> String {
        let dir = std::env::temp_dir().join(format!("axon-asset-{}", std::process::id()));
        let _ = std::fs::create_dir_all(&dir);
        let path = dir.join("hello.txt");
        let _ = std::fs::write(&path, "hello from disk");
        crate::assets::from_file(path)
    }

    #[axon]
    fn asset_count(&self) -> usize {
        crate::assets::count()
    }

    #[axon]
    fn asset_release(&self, url: String) -> bool {
        crate::assets::release(&url)
    }

    #[axon]
    fn boom(&self) -> Result<Value, axon::InvokeError> {
        // 与 Python 的 TestController.boom()（ValueError("boom")）同文案。
        Err(axon::InvokeError::typed("ValueError", "boom"))
    }

    #[axon]
    fn call_js_echo(&self, s: String) -> Result<serde_json::Value, axon_controller::InvokeError> {
        hook("echo", vec![json!(s)])
    }

    #[axon]
    fn call_js_async(&self, s: String) -> Result<serde_json::Value, axon_controller::InvokeError> {
        hook("asyncEcho", vec![json!(s)])
    }

    #[axon]
    fn read_js_value(&self) -> Result<serde_json::Value, axon_controller::InvokeError> {
        axon_controller::js::get("JSBridge", "value", 5000).map_err(hook_error)
    }

    #[axon]
    fn write_js_value(&self, value: i64) -> Result<bool, axon_controller::InvokeError> {
        axon_controller::js::set("JSBridge", "value", json!(value), 5000).map_err(hook_error)?;
        Ok(true)
    }

    #[axon]
    fn call_js_boom(&self) -> Result<serde_json::Value, axon_controller::InvokeError> {
        hook("boom", Vec::new())
    }

    #[axon]
    fn call_js_kwargs(
        &self,
        a: i64,
        b: i64,
    ) -> Result<serde_json::Value, axon_controller::InvokeError> {
        let mut kwargs = serde_json::Map::new();
        kwargs.insert("b".into(), json!(b));
        axon_controller::js::call_with_kwargs("JSBridge", "echo", vec![json!(a)], kwargs, 5000)
            .map_err(hook_error)
    }

    #[axon]
    fn reset_codec_flag(&self) -> bool {
        JS_CODEC.store(false, std::sync::atomic::Ordering::SeqCst);
        true
    }

    #[axon]
    fn codec_flag(&self) -> bool {
        JS_CODEC.load(std::sync::atomic::Ordering::SeqCst)
    }

    #[axon]
    fn big_text(&self, n: usize) -> String {
        let row = r#"{"sym":"600000.SH","px":12.34,"ts":1764000000}"#;
        let mut out = String::with_capacity(n);
        while out.len() < n {
            out.push_str(row);
        }
        out.truncate(n);
        out
    }

    #[axon]
    fn text_len(&self, text: String) -> usize {
        text.len()
    }

    #[axon]
    fn echo_trap_obj(&self) -> Value {
        json!({ "__axon_gz": TRAP_GZ_B64 })
    }

    #[axon]
    fn echo_obj(&self, obj: Value) -> Value {
        let kind = match &obj {
            Value::Object(_) => "dict",
            Value::Array(_) => "list",
            Value::String(_) => "str",
            Value::Number(_) => "int",
            Value::Bool(_) => "bool",
            Value::Null => "NoneType",
        };
        json!({ "type": kind, "value": obj })
    }

    #[axon]
    fn get_counter(&self) -> i64 {
        self.counter
    }

    #[axon(get = "counter")]
    fn counter(&self) -> i64 {
        self.counter
    }

    #[axon(set = "counter")]
    fn set_counter(&mut self, value: i64) {
        self.counter = value;
    }

    #[axon(get = "big_prop")]
    fn big_prop(&self) -> String {
        "x".repeat(GZ_THRESHOLD + 1024)
    }

    #[axon(get = "trap_prop")]
    fn trap_prop(&self) -> Value {
        json!({ "__axon_gz": TRAP_GZ_B64 })
    }
}
