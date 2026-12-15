//! Axon 的 Tauri 2 宿主示例：控制器写在应用侧，宿主库只负责窗口、协议与回推。

use std::path::PathBuf;

use axon_tauri_host::builder;

struct Greeter;

#[axon_controller::controller]
impl Greeter {
    #[axon]
    fn greet(&self) -> String {
        "你好，Tauri！这句话来自 Rust。".into()
    }

    #[axon]
    fn echo(&self, text: String) -> String {
        text
    }

    #[axon]
    fn blob(&self, size: u32) -> String {
        "x".repeat(size as usize)
    }

    #[axon]
    fn echo_obj(&self, value: serde_json::Value) -> serde_json::Value {
        value
    }

    #[axon]
    fn ping_js(&self) -> String {
        match axon_controller::js::call("MyJs", "ping", Vec::new(), 5000) {
            Ok(value) => value.as_str().unwrap_or("?").to_string(),
            Err(error) => format!("ERR {error}"),
        }
    }
}

fn web_root() -> PathBuf {
    std::env::var_os("AXON_WEB_ROOT")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("web"))
}

fn main() {
    let mut controllers: Vec<Box<dyn axon_controller::Server>> = vec![Box::new(Greeter)];
    if std::env::var("AXON_TEST_CONTROLLER").as_deref() == Ok("1") {
        controllers.push(Box::new(
            axon_tauri_host::test_controller::TestController::default(),
        ));
        controllers.push(Box::new(
            axon_tauri_host::test_controller::PYAxonStoreSyncManager,
        ));
    }
    builder(controllers, web_root())
        .run(tauri::generate_context!())
        .expect("Tauri 启动失败");
}
