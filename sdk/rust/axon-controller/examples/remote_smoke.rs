//! 远程控制器通道冒烟：宿主 spawn 一个 stdio 控制器进程，按 controller 路由请求。
//!
//! 用法：`cargo run -p axon-controller --example remote_smoke -- <命令> [参数…]`
//! 例：`cargo run --example remote_smoke -- /tmp/axon-echo`

use std::time::Duration;

use axon_controller::Host;
use serde_json::json;

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let Some(command) = args.first() else {
        eprintln!("用法: remote_smoke <命令> [参数…]");
        std::process::exit(2);
    };
    let mut host = Host::new(Vec::new()).expect("空宿主");
    // 需要可变？spawn_remote 是 &self；这里用 Box::leak 前先构造。
    let _ = &mut host;
    let host = Host::new(Vec::new()).expect("空宿主");
    let names = match host.spawn_remote(command, &args[1..], &[]) {
        Ok(names) => names,
        Err(error) => {
            eprintln!("REMOTE FAIL spawn: {error}");
            std::process::exit(1);
        }
    };
    println!("REMOTE controllers={names}");
    let reply = host.dispatch_line(
        &json!({
            "call_id": "c1",
            "controller": "Echo",
            "type": "call",
            "name": "add",
            "args": [2, 3]
        })
        .to_string(),
    );
    let parsed: serde_json::Value = serde_json::from_str(&reply).unwrap();
    let ok = parsed.get("ok") == Some(&json!(true)) && parsed.get("value") == Some(&json!(5));
    println!("REMOTE reply={reply}");
    std::thread::sleep(Duration::from_millis(100));
    if ok {
        println!("REMOTE PASS");
    } else {
        println!("REMOTE FAIL add={reply}");
        std::process::exit(1);
    }
}
