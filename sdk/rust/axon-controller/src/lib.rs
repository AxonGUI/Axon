//! Axon 控制器 SDK（Rust）。
//!
//! ```no_run
//! use axon_controller as axon;
//!
//! struct Echo { total: i32 }
//!
//! #[axon::controller]
//! impl Echo {
//!     #[axon] fn add(&self, a: i32, b: i32) -> i32 { a + b }
//! }
//!
//! fn main() {
//!     axon::serve(vec![Box::new(Echo { total: 0 })]);
//! }
//! ```

use std::io::{BufRead, Write};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};

use serde::Serialize;
use serde_json::{Map, Value};

pub mod codec;

pub mod js;

pub mod remote;

pub use axon_controller_macros::controller;

/// 调用失败：`type` 是给人看的错误类型名（协议错误固定 `AxonInvokeError`）。
#[derive(Debug, Clone)]
pub struct InvokeError {
    pub type_name: String,
    pub message: String,
    pub traceback: String,
}

impl InvokeError {
    pub fn new(kind: &str, message: impl Into<String>) -> Self {
        Self {
            type_name: kind.to_string(),
            message: message.into(),
            traceback: String::new(),
        }
    }

    pub fn typed(kind: impl Into<String>, message: impl Into<String>) -> Self {
        let mut error = Self::new("", "");
        error.type_name = kind.into();
        error.message = message.into();
        // 与 Python 宿主同一形状：`message` 是首行摘要，`traceback` 以
        // `Traceback (most recent call last):` 开头（JS 侧 AxonRemoteError 靠它
        // 把 message/detail 拆开）。
        error.traceback = format!(
            "Traceback (most recent call last):\n{}",
            std::backtrace::Backtrace::force_capture()
        );
        error
    }
}

fn python_traceback(kind: &str, message: &str) -> String {
    format!("Traceback (most recent call last):\n  File \"<rust host>\", line 0, in dispatch\n{kind}: {message}")
}

/// 与 Python 宿主 `AxonKernel.get_attr` 同文案：`Property {prop} of Controller
/// {controller} of Web {web} not found`，类型是 RuntimeError。
pub fn not_found(controller: &str, prop: &str, web: &str) -> InvokeError {
    let message = format!("Property {prop} of Controller {controller} of Web {web} not found");
    InvokeError {
        type_name: "RuntimeError".into(),
        message: message.clone(),
        traceback: python_traceback("RuntimeError", &message),
    }
}

/// 与 Python 宿主 `AxonKernel.get` 同文案：`Controller {controller} of Web {web} not found`。
pub fn controller_not_found(controller: &str, web: &str) -> InvokeError {
    let message = format!("Controller {controller} of Web {web} not found");
    InvokeError {
        type_name: "RuntimeError".into(),
        message: message.clone(),
        traceback: python_traceback("RuntimeError", &message),
    }
}

impl std::fmt::Display for InvokeError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "{}: {}", self.type_name, self.message)
    }
}

impl std::error::Error for InvokeError {}

pub fn protocol_error(kind: &str, name: &str) -> InvokeError {
    InvokeError::new("AxonInvokeError", format!("{kind}: {name}"))
}

/// 一个控制器要暴露给 JS 的入口。用 `#[axon::controller]` 自动生成，不建议手写。
pub trait Server: Send {
    fn name(&self) -> &'static str;
    fn methods(&self) -> Vec<&'static str>;
    fn props(&self) -> Vec<&'static str>;
    fn call(
        &mut self,
        method: &str,
        args: &[Value],
        kwargs: &Map<String, Value>,
    ) -> Result<Value, InvokeError>;
    fn get(&self, name: &str) -> Result<Value, InvokeError>;
    fn set(&mut self, name: &str, value: &Value) -> Result<Value, InvokeError>;
}

/// 取参数：关键字参数按名字优先，其余按位置。
pub fn arg<T: serde::de::DeserializeOwned>(
    args: &[Value],
    kwargs: &Map<String, Value>,
    index: usize,
    name: &str,
) -> Result<T, InvokeError> {
    let raw = if let Some(value) = kwargs.get(name) {
        value.clone()
    } else {
        args.get(index)
            .cloned()
            .ok_or_else(|| protocol_error("argument_missing", name))?
    };
    serde_json::from_value(raw)
        .map_err(|error| protocol_error("bad_argument", &format!("{name}: {error}")))
}

pub fn to_value<T: Serialize>(value: T) -> Result<Value, InvokeError> {
    serde_json::to_value(value).map_err(|error| protocol_error("encode_failed", &error.to_string()))
}

struct Registry {
    name: &'static str,
    methods: Vec<&'static str>,
    props: Vec<&'static str>,
    server: Mutex<Box<dyn Server>>,
}

/// 进程内宿主：把一组控制器装进注册表，`dispatch` 一条请求、返回一条响应。
///
/// stdio 的 `serve` 与 Tauri/其它图形宿主共用它，语义只有一份。
pub struct Host {
    registry: Vec<Registry>,
    codec: bool,
    remotes: Mutex<Vec<std::sync::Arc<remote::Remote>>>,
}

impl Host {
    pub fn new(controllers: Vec<Box<dyn Server>>) -> Result<Self, String> {
        Self::with_codec(controllers, false)
    }

    /// `codec` 为真时：入参先解码、回包前编码（与 Python 端 `AxonCodec` 同规则）。
    pub fn with_codec(controllers: Vec<Box<dyn Server>>, codec: bool) -> Result<Self, String> {
        let mut registry = Vec::new();
        for controller in controllers {
            let name = controller.name();
            if registry.iter().any(|entry: &Registry| entry.name == name) {
                return Err(format!("控制器名重复: {name}"));
            }
            registry.push(Registry {
                name,
                methods: controller.methods(),
                props: controller.props(),
                server: Mutex::new(controller),
            });
        }
        Ok(Self {
            registry,
            codec,
            remotes: Mutex::new(Vec::new()),
        })
    }

    pub fn hello(&self) -> Value {
        hello(&self.registry)
    }

    /// 挂一个远程控制器进程（协议 v2）；返回它的控制器名（hello 里声明的）。
    pub fn spawn_remote(
        &self,
        command: &str,
        args: &[String],
        envs: &[(String, String)],
    ) -> Result<String, String> {
        let remote = remote::Remote::spawn(command, args, envs)?;
        let names: Vec<String> = remote.controllers.keys().cloned().collect();
        self.remotes.lock().unwrap().push(remote);
        Ok(names.join(","))
    }

    /// 一条 JSON 行 → 一条 JSON 响应（字符串，不含换行）。
    pub fn dispatch_line(&self, line: &str) -> String {
        let parsed: Value = match serde_json::from_str(line) {
            Ok(value) => value,
            Err(error) => {
                let response = error_response(
                    Value::Null,
                    protocol_error("bad_request", &error.to_string()),
                );
                return serde_json::to_string(&response).unwrap_or_else(|_| "{}".into());
            }
        };
        let controller = parsed
            .get("controller_id")
            .or_else(|| parsed.get("controller"))
            .and_then(Value::as_str)
            .unwrap_or("");
        let local = self.registry.iter().any(|entry| entry.name == controller);
        if !controller.is_empty() && !local {
            let remote = self
                .remotes
                .lock()
                .unwrap()
                .iter()
                .find(|remote| remote.has(controller))
                .cloned();
            if let Some(remote) = remote {
                return match remote.request(&parsed) {
                    Ok(reply) => serde_json::to_string(&reply).unwrap_or_else(|_| "{}".into()),
                    Err(error) => {
                        let id = parsed
                            .get("call_id")
                            .or_else(|| parsed.get("id"))
                            .cloned()
                            .unwrap_or(Value::Null);
                        let response =
                            error_response(id, protocol_error("remote_unavailable", &error));
                        serde_json::to_string(&response).unwrap_or_else(|_| "{}".into())
                    }
                };
            }
        }
        let response = dispatch_parsed(parsed, &self.registry, self.codec);
        serde_json::to_string(&response).unwrap_or_else(|_| "{}".into())
    }

    pub fn take_remote_events(&self) -> Vec<Value> {
        self.remotes
            .lock()
            .unwrap()
            .iter()
            .flat_map(|remote| remote.take_events())
            .collect()
    }
}

/// 启动控制器进程：读 stdin 的 JSON 行，写 stdout。
pub fn serve(controllers: Vec<Box<dyn Server>>) -> i32 {
    let host = match Host::new(controllers) {
        Ok(host) => host,
        Err(error) => {
            eprintln!("{error}");
            return 2;
        }
    };
    write_line(&host.hello());
    let stdin = std::io::stdin();
    let host = Arc::new(host);
    let mut workers = Vec::new();
    for line in stdin.lock().lines() {
        let Ok(line) = line else { break };
        if line.trim().is_empty() {
            continue;
        }
        let host = Arc::clone(&host);
        workers.push(std::thread::spawn(move || {
            write_text(&host.dispatch_line(&line));
        }));
    }
    for worker in workers {
        let _ = worker.join();
    }
    0
}

fn hello(registry: &[Registry]) -> Value {
    let mut controllers = Map::new();
    for entry in registry {
        let mut info = Map::new();
        info.insert(
            "methods".into(),
            Value::Array(
                entry
                    .methods
                    .iter()
                    .map(|m| Value::String((*m).into()))
                    .collect(),
            ),
        );
        info.insert(
            "props".into(),
            Value::Array(
                entry
                    .props
                    .iter()
                    .map(|p| Value::String((*p).into()))
                    .collect(),
            ),
        );
        controllers.insert(entry.name.to_string(), Value::Object(info));
    }
    serde_json::json!({
        "op": "hello",
        "protocol": 2,
        "controllers": Value::Object(controllers),
    })
}

fn dispatch_parsed(parsed: Value, registry: &[Registry], codec: bool) -> Value {
    // 两种请求形状都收：stdio 控制器用 `{id,controller,op,name}`，
    // 图形宿主（Tauri/pywebview 的 JS 侧）用 `{call_id,controller_id,type,prop}`。
    let id = parsed
        .get("call_id")
        .or_else(|| parsed.get("id"))
        .cloned()
        .unwrap_or(Value::Null);
    let controller_name = parsed
        .get("controller_id")
        .or_else(|| parsed.get("controller"))
        .and_then(Value::as_str)
        .unwrap_or("");
    // 窗口名只用于错误文案（与 Python 宿主同文案）；stdio 控制器可以不带。
    let web_name = parsed.get("web_name").and_then(Value::as_str).unwrap_or("");
    // 只有一个控制器且请求没带 `controller` 时，默认就是它（与 Node / Go / C# 一致）。
    let resolved = if controller_name.is_empty() && registry.len() == 1 {
        registry[0].name
    } else {
        controller_name
    };
    let Some(entry) = registry.iter().find(|entry| entry.name == resolved) else {
        let error = if resolved.is_empty() {
            protocol_error(
                "unknown_controller",
                &format!("未指定 controller（进程内 {} 个）", registry.len()),
            )
        } else {
            controller_not_found(resolved, web_name)
        };
        return error_response(id, error);
    };
    let op = parsed
        .get("type")
        .or_else(|| parsed.get("op"))
        .and_then(Value::as_str)
        .unwrap_or("");
    let empty_args = Vec::new();
    let empty_kwargs = Map::new();
    let args = parsed
        .get("args")
        .and_then(Value::as_array)
        .unwrap_or(&empty_args);
    let kwargs = parsed
        .get("kwargs")
        .and_then(Value::as_object)
        .unwrap_or(&empty_kwargs);
    let (args, kwargs) = if codec {
        (
            args.iter().map(codec::decode).collect::<Vec<Value>>(),
            kwargs
                .iter()
                .map(|(key, value)| (key.clone(), codec::decode(value)))
                .collect::<Map<String, Value>>(),
        )
    } else {
        (args.to_vec(), kwargs.clone())
    };
    let target = parsed
        .get("prop")
        .or_else(|| parsed.get("name"))
        .and_then(Value::as_str)
        .unwrap_or("");
    if op == "set" && entry.methods.contains(&target) {
        return error_response(id, protocol_error("property_is_method", target));
    }
    let mut server = match entry.server.lock() {
        Ok(guard) => guard,
        Err(poisoned) => poisoned.into_inner(),
    };
    let result = match op {
        "call" => server.call(target, &args, &kwargs),
        "get" => server.get(target),
        "set" => {
            let value = parsed
                .get("value")
                .cloned()
                .or_else(|| args.first().cloned())
                .unwrap_or(Value::Null);
            server.set(target, &value)
        }
        other => Err(protocol_error("unknown_op", other)),
    };
    match result {
        Ok(value) => ok_response(id, if codec { codec::encode(&value) } else { value }),
        Err(error) => error_response(id, python_compat(error, &entry.name, web_name)),
    }
}

/// 把内核风格（`method_not_found: nope`）翻译成与 Python 宿主同样的文案：
/// `RuntimeError: Property nope of Controller X of Web Y not found`。
/// 前端 `AxonRemoteError` 的 `message` 只留首行，两端一致才谈得上同一语义。
fn python_compat(error: InvokeError, controller: &str, web: &str) -> InvokeError {
    if error.type_name != "AxonInvokeError" {
        return error;
    }
    for prefix in ["method_not_found: ", "property_not_found: "] {
        if let Some(prop) = error.message.strip_prefix(prefix) {
            return not_found(controller, prop, web);
        }
    }
    error
}

fn ok_response(id: Value, value: Value) -> Value {
    let mut response = Map::new();
    response.insert("id".into(), id);
    response.insert("ok".into(), Value::Bool(true));
    response.insert("value".into(), value);
    Value::Object(response)
}

fn error_response(id: Value, error: InvokeError) -> Value {
    let mut payload = Map::new();
    payload.insert("type".into(), Value::String(error.type_name));
    payload.insert("message".into(), Value::String(error.message));
    if !error.traceback.is_empty() {
        payload.insert("traceback".into(), Value::String(error.traceback));
    }
    let mut response = Map::new();
    response.insert("id".into(), id);
    response.insert("ok".into(), Value::Bool(false));
    response.insert("error".into(), Value::Object(payload));
    Value::Object(response)
}

static WRITE_LOCK: Mutex<()> = Mutex::new(());
static SHUTDOWN: AtomicBool = AtomicBool::new(false);

fn write_text(text: &str) {
    let mut out = std::io::stdout().lock();
    let _ = out.write_all(text.as_bytes());
    let _ = out.write_all(b"\n");
    let _ = out.flush();
}

fn write_line(message: &Value) {
    if SHUTDOWN.load(Ordering::Relaxed) {
        return;
    }
    let text = serde_json::to_string(message).unwrap_or_else(|_| "{}".into());
    let _guard = WRITE_LOCK.lock().unwrap_or_else(|error| error.into_inner());
    let stdout = std::io::stdout();
    let mut handle = stdout.lock();
    let _ = writeln!(handle, "{text}");
    let _ = handle.flush();
}
