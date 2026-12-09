# Axon Rust 控制器 SDK

## 作为依赖引入

Rust SDK 还没发到 crates.io，用 git 依赖：

```toml
[dependencies]
axon-controller = { git = "https://github.com/AxonGUI/Axon", branch = "main" }
serde_json = "1"
```

（`branch = "main"` 会跟随最新；需要固定就换成 `rev = "<commit>"`。）

```rust
use axon_controller as axon;

struct Echo { total: i32 }

#[axon::controller]
impl Echo {
    #[axon] fn add(&self, a: i32, b: i32) -> i32 { a + b }
    #[axon(name = "echo")] fn echo_text(&self, text: String) -> String { format!("remote:{text}") }
    #[axon(get = "total")] fn total(&self) -> i32 { self.total }
    #[axon(set = "total")] fn set_total(&mut self, value: i32) { self.total = value; }
}

fn main() {
    axon::serve(vec![Box::new(Echo { total: 0 })]);
}
```

```bash
cargo build --release -p axon-echo
./target/release/axon-echo
```

Python 侧：

```python
from axon.AxonGUI import AxonGUI

from axon import AxonController, RemoteController

AxonController.register(
    RemoteController("Echo", "sdk/rust/target/release/axon-echo", [])
)
```

## 约定

`#[axon::controller]` 作用在 `impl` 块上，给每个带 `#[axon]` 的方法生成分发：

| 写法 | 含义 |
| --- | --- |
| `#[axon] fn add(...)` | 方法名 `add` |
| `#[axon(name = "echo")]` | 指定名字（Rust 方法名带下划线时常用）|
| `#[axon(get = "total")]` | 属性读：`Axon.Ctl.total` |
| `#[axon(set = "total")]` | 属性写：`Axon.Ctl.total = 9` |
| 返回 `Result<T, InvokeError>` | 变成远端异常；`InvokeError::typed("RangeError", "...")` 指定类型名 |

参数按 `serde_json::from_value` 转换（整数不收小数）；调用方传 `kwargs` 时按参数名匹配，未匹配的按位置。
协议级错误统一 `type: "AxonInvokeError"`。

## 一致性检查

```bash
cargo build --release -p axon-echo -p axon-multi
AXON_CONFORMANCE_PROFILE=rust node sdk/node/conformance.mjs sdk/rust/target/release/axon-echo
AXON_CONFORMANCE_PROFILE=rust AXON_CONFORMANCE_MULTI="sdk/rust/target/release/axon-multi" \
  node sdk/node/conformance.mjs sdk/rust/target/release/axon-echo
```
