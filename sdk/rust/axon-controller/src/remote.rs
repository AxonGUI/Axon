//! 远程控制器进程（协议 v2，stdio JSON 行）——宿主侧客户端。
//!
//! 宿主 spawn 一个控制器进程，读它的 hello 得到控制器表；之后按 `controller`
//! 路由请求，等对方回 `{id, ok, value|error}`；对方推上来的 `op:"event"` 行进
//! `events` 队列，由宿主转发给页面。

use std::collections::HashMap;
use std::io::{BufRead, BufReader, Write};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::mpsc::{channel, Receiver, Sender};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use serde_json::{Map, Value};

pub struct Remote {
    pub command: String,
    /// hello 里的 `controllers`（名 → {methods, props}）。
    pub controllers: HashMap<String, Value>,
    child: Mutex<Child>,
    stdin: Mutex<ChildStdin>,
    pending: Mutex<HashMap<String, Sender<Value>>>,
    events: Mutex<Vec<Value>>,
    next_id: Mutex<u64>,
}

impl Remote {
    /// 启动进程并完成 hello 握手。`args` 是命令行参数，`envs` 额外环境变量。
    pub fn spawn(
        command: &str,
        args: &[String],
        envs: &[(String, String)],
    ) -> Result<Arc<Self>, String> {
        let mut cmd = Command::new(command);
        cmd.args(args)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::inherit());
        for (key, value) in envs {
            cmd.env(key, value);
        }
        let mut child = cmd
            .spawn()
            .map_err(|error| format!("启动 {command} 失败: {error}"))?;
        let stdin = child.stdin.take().ok_or("拿不到 stdin")?;
        let stdout = child.stdout.take().ok_or("拿不到 stdout")?;
        let mut reader = BufReader::new(stdout);
        let hello = read_line(&mut reader, Duration::from_secs(60))?
            .ok_or("控制器没有发 hello（进程退出？）")?;
        let parsed: Value =
            serde_json::from_str(&hello).map_err(|e| format!("hello 不是 JSON: {e}"))?;
        if parsed.get("op").and_then(Value::as_str) != Some("hello") {
            return Err(format!("第一行不是 hello: {hello}"));
        }
        let mut controllers = HashMap::new();
        if let Some(map) = parsed.get("controllers").and_then(Value::as_object) {
            for (name, info) in map {
                controllers.insert(name.clone(), info.clone());
            }
        }
        let remote = Arc::new(Self {
            command: command.to_string(),
            controllers,
            child: Mutex::new(child),
            stdin: Mutex::new(stdin),
            pending: Mutex::new(HashMap::new()),
            events: Mutex::new(Vec::new()),
            next_id: Mutex::new(0),
        });
        let weak = Arc::downgrade(&remote);
        std::thread::spawn(move || {
            let mut reader = reader;
            while let Ok(Some(line)) = read_line(&mut reader, Duration::from_secs(3600)) {
                let Ok(value) = serde_json::from_str::<Value>(&line) else {
                    continue;
                };
                let Some(remote) = weak.upgrade() else { break };
                if value.get("op").and_then(Value::as_str) == Some("event") {
                    remote.events.lock().unwrap().push(value);
                    continue;
                }
                if let Some(id) = value.get("id").and_then(Value::as_str) {
                    let sender = remote.pending.lock().unwrap().remove(id);
                    if let Some(sender) = sender {
                        let _ = sender.send(value);
                    }
                }
            }
        });
        Ok(remote)
    }

    pub fn has(&self, controller: &str) -> bool {
        self.controllers.contains_key(controller)
    }

    /// 把一条请求转给远程进程并等回包（30s 超时）。返回 `{id, ok, value|error}`。
    pub fn request(&self, parsed: &Value) -> Result<Value, String> {
        // 用前端的 call_id 当远程 id：回包必须能被 JS 的 promise 认领，
        // 换一个内部 id 会让前端每条调用都等不到回执。
        let id = parsed
            .get("call_id")
            .or_else(|| parsed.get("id"))
            .and_then(Value::as_str)
            .map(str::to_string)
            .unwrap_or_else(|| {
                let mut next = self.next_id.lock().unwrap();
                *next += 1;
                format!("r{}", *next)
            });
        let (tx, rx): (Sender<Value>, Receiver<Value>) = channel();
        self.pending.lock().unwrap().insert(id.clone(), tx);
        // 宿主收到的 JS 形状是 `{type, controller_id, func|prop}`；远程进程按规范
        // 认 `{op, controller, name}`。字段名对不上时远程会回 method_not_found。
        let op = parsed
            .get("type")
            .or_else(|| parsed.get("op"))
            .and_then(Value::as_str)
            .unwrap_or("");
        let controller = parsed
            .get("controller_id")
            .or_else(|| parsed.get("controller"))
            .and_then(Value::as_str)
            .unwrap_or("");
        let name = parsed
            .get("func")
            .or_else(|| parsed.get("name"))
            .or_else(|| parsed.get("prop"))
            .and_then(Value::as_str)
            .unwrap_or("");
        let mut message = Map::new();
        message.insert("id".into(), Value::String(id.clone()));
        message.insert("controller".into(), Value::String(controller.into()));
        message.insert("op".into(), Value::String(op.into()));
        message.insert("name".into(), Value::String(name.into()));
        for key in ["args", "kwargs"] {
            if let Some(value) = parsed.get(key) {
                message.insert(key.to_string(), value.clone());
            }
        }
        // 前端 set 的载荷是 `args:[value]`（与 call 同形），远程协议要的是 `value`。
        let value = parsed.get("value").cloned().or_else(|| {
            parsed
                .get("args")
                .and_then(Value::as_array)
                .and_then(|args| args.first())
                .cloned()
        });
        if op == "set" {
            if let Some(value) = value {
                message.insert("value".into(), value);
            }
        } else if let Some(value) = parsed.get("value") {
            message.insert("value".into(), value.clone());
        }
        let line = serde_json::to_string(&Value::Object(message)).map_err(|e| e.to_string())?;
        {
            let mut stdin = self.stdin.lock().unwrap();
            writeln!(stdin, "{line}").map_err(|e| format!("写给 {} 失败: {e}", self.command))?;
            stdin.flush().ok();
        }
        match rx.recv_timeout(Duration::from_secs(30)) {
            Ok(reply) => Ok(reply),
            Err(_) => {
                self.pending.lock().unwrap().remove(&id);
                Err(format!("{} 在 30s 内没有回包", self.command))
            }
        }
    }

    pub fn take_events(&self) -> Vec<Value> {
        std::mem::take(&mut *self.events.lock().unwrap())
    }
}

impl Drop for Remote {
    fn drop(&mut self) {
        if let Ok(mut child) = self.child.lock() {
            let _ = child.kill();
        }
    }
}

fn read_line(
    reader: &mut BufReader<std::process::ChildStdout>,
    _timeout: Duration,
) -> Result<Option<String>, String> {
    let mut line = String::new();
    match reader.read_line(&mut line) {
        Ok(0) => Ok(None),
        Ok(_) => Ok(Some(line.trim_end().to_string())),
        Err(error) => Err(error.to_string()),
    }
}
