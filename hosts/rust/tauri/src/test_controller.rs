//! 验证台用的 TestController（Tauri/Rust 宿主）。
//!
//! 与 `core-py/tests/controllers.py` 的方法面保持一致；Rust 内核还没有的语义
//! （store / asset / 宿主调 JS / 事件总线）在页面侧按前缀记 skip，不假装通过。

use axon_controller as axon;
use serde_json::{json, Value};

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

#[axon::controller]
impl TestController {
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
    fn boom(&self) -> Result<Value, axon::InvokeError> {
        Err(axon::InvokeError::typed("RangeError", "rust-boom"))
    }

    #[axon]
    fn reset_codec_flag(&self) -> bool {
        true
    }

    #[axon]
    fn codec_flag(&self) -> bool {
        false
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
