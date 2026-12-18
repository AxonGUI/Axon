//! 宿主侧 store：JS 的 `AxonStore` 与 Rust 控制器共用同一份表。
//!
//! 语义对齐 Python 的 `axon/AxonStore.py`：
//! - JS `new AxonStore(id)` 会发 `PYAxonStoreSyncManager.createStore(id, web)` →
//!   窗口登记进 `webs[id]`；
//! - JS 的 `prop.set(v)` 会发 `__AxonStore_<id>__.set(key, value)` → 写入表；
//! - 任一侧写入后，把 `setFromPeer(key, value)` 推给持有该 store 的所有窗口
//!   （`setFromPeer` 只改 JS 侧本地值，不会再回推，因此不会循环）。

use std::collections::HashMap;
use std::sync::{Mutex, OnceLock};

use serde_json::Value;

#[derive(Default)]
struct StoreState {
    values: HashMap<String, HashMap<String, Value>>,
    webs: HashMap<String, Vec<String>>,
}

static STORES: OnceLock<Mutex<StoreState>> = OnceLock::new();

fn state() -> &'static Mutex<StoreState> {
    STORES.get_or_init(|| Mutex::new(StoreState::default()))
}

/// 登记一个窗口持有这个 store（`createStore`）。重复调用幂等。
pub fn create(id: &str, web: &str) {
    let mut st = state().lock().unwrap_or_else(|e| e.into_inner());
    st.values.entry(id.to_string()).or_default();
    let list = st.webs.entry(id.to_string()).or_default();
    if !list.iter().any(|item| item == web) {
        list.push(web.to_string());
    }
}

/// 取消窗口对 store 的持有（`deleteStore`）；没有窗口持有时整张表一起丢掉。
pub fn remove_web(id: &str, web: &str) {
    let mut st = state().lock().unwrap_or_else(|e| e.into_inner());
    let empty = match st.webs.get_mut(id) {
        Some(list) => {
            list.retain(|item| item != web);
            list.is_empty()
        }
        None => true,
    };
    if empty {
        st.webs.remove(id);
        st.values.remove(id);
    }
}

/// 读 store 里的一个值；没有就是 null。
pub fn read(id: &str, key: &str) -> Value {
    let st = state().lock().unwrap_or_else(|e| e.into_inner());
    st.values
        .get(id)
        .and_then(|store| store.get(key))
        .cloned()
        .unwrap_or(Value::Null)
}

/// 写 store 并推 `setFromPeer` 给持有该 store 的所有窗口。
///
/// 写方可能在宿主请求线程里（`DemoController.store_write` 或 JS 的 `set`），
/// 推给前端要等回包，所以用短超时（1.5s）并且失败不影响写入结果。
pub fn write(id: &str, key: &str, value: Value) {
    let webs = {
        let mut st = state().lock().unwrap_or_else(|e| e.into_inner());
        st.values
            .entry(id.to_string())
            .or_default()
            .insert(key.to_string(), value.clone());
        st.webs.get(id).cloned().unwrap_or_default()
    };
    if webs.is_empty() {
        return;
    }
    let controller = format!("__AxonStore_{id}__");
    let args = vec![Value::String(key.to_string()), value];
    for web in webs {
        let _ = crate::runtime::call_js(
            &web,
            &controller,
            "setFromPeer",
            args.clone(),
            1500,
        );
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn store_is_shared_between_rust_and_js_protocol() {
        create("test-store-shared", "win-a");
        create("test-store-shared", "win-a");
        assert_eq!(read("test-store-shared", "k"), Value::Null);
        write("test-store-shared", "k", json!({"n": 1}));
        assert_eq!(read("test-store-shared", "k"), json!({"n": 1}));
        // 另一个窗口也登记后，表还在；最后一个窗口离开才清空
        create("test-store-shared", "win-b");
        remove_web("test-store-shared", "win-a");
        assert_eq!(read("test-store-shared", "k"), json!({"n": 1}));
        remove_web("test-store-shared", "win-b");
        assert_eq!(read("test-store-shared", "k"), Value::Null);
    }
}
