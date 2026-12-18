//! 宿主事件总线：JS `AxonEvent.dispatchPYEvent` 发来的事件送到 Rust 监听器。
//!
//! 与 Python `AxonEvent.add_listener(type, callback)` 对齐：`callback(*args)`
//! 收到的是事件名后面的参数。事件由宿主装好的 `AxonEvent` 控制器（见
//! `test_controller::AxonEvent`）转进来；监听器在 `axon_handle` 的请求线程里
//! 被调用，需要碰窗口时请用 [`crate::runtime::run_on_main_thread`]。

use std::collections::HashMap;
use std::sync::{Arc, Mutex, OnceLock};

use serde_json::Value;

type Listener = Arc<dyn Fn(&[Value]) + Send + Sync>;

static LISTENERS: OnceLock<Mutex<HashMap<String, Vec<Listener>>>> = OnceLock::new();

fn listeners() -> &'static Mutex<HashMap<String, Vec<Listener>>> {
    LISTENERS.get_or_init(|| Mutex::new(HashMap::new()))
}

/// 登记一个事件监听器。`event` 是事件名（例如 `demo:pong`）。
pub fn on<F>(event: &str, listener: F)
where
    F: Fn(&[Value]) + Send + Sync + 'static,
{
    let mut map = listeners().lock().unwrap_or_else(|e| e.into_inner());
    map.entry(event.to_string())
        .or_default()
        .push(Arc::new(listener));
}

/// 把一次 JS 发来的事件分发给监听器；返回命中的监听器数量。
pub fn dispatch(event: &str, args: &[Value]) -> usize {
    let handlers: Vec<Listener> = {
        let map = listeners().lock().unwrap_or_else(|e| e.into_inner());
        map.get(event).cloned().unwrap_or_default()
    };
    for handler in &handlers {
        handler(args);
    }
    handlers.len()
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    use std::sync::atomic::{AtomicUsize, Ordering};

    #[test]
    fn listeners_receive_args_and_return_count() {
        static HITS: AtomicUsize = AtomicUsize::new(0);
        on("test:event", |args| {
            if args == [json!("a"), json!(1)] {
                HITS.fetch_add(1, Ordering::SeqCst);
            }
        });
        assert_eq!(dispatch("test:event", &[json!("a"), json!(1)]), 1);
        assert_eq!(HITS.load(Ordering::SeqCst), 1);
        assert_eq!(dispatch("test:missing", &[]), 0);
    }
}
