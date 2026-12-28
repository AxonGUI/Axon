# Axon 多宿主设计（设计稿）

> 状态：设计稿 v0.2 · 2026-12-10 · 未实现
> 读者：框架维护者、实现者；不是用户文档（用户文档在 AxonDocs）

这套文档定义 Axon 从「PySide6 + Python 单一宿主」走向「多宿主 + 多份内核 + 一份规范」的完整设计。所有结论以本目录为准；实现与设计不一致时，先改设计再改代码。

## 一页结论

- **宿主 = 后端主语言**。选定宿主，进程内控制器就用宿主语言写；其他语言一律 sidecar，走现有的多语言控制器协议（`spec/controller.md`），没有第五种机制。
- **五种套餐**：PySide6+Python、pywebview+Python、Tauri v2+Rust、MyGo+Go、Qt6+C++。
- **四份内核**：Python（前两个宿主共用）、Rust、Go（MyGo 宿主）、C++。前端（`core-js`）一份，不变。
- **一份规范 + 一套一致性套件**：各份内核由 `tests/run_web_tests.py` 与跨语言一致性断言当裁判。
- **同步调用只在 QWebChannel 宿主成立**；其余宿主 `sync=false`，API 形状从「返回值」降级为 Promise——这是唯一会传染到应用代码的差异。

## 文档索引

> 实现进度以 [language-matrix.md §8](language-matrix.md) 的表格为准。

| 文档 | 内容 |
| --- | --- |
| [host-protocol.md](host-protocol.md) | 宿主契约：窗口、scheme、session、崩溃、load、caps |
| [transport.md](transport.md) | 前端传输契约 `IAxonTransport`、同步语义、三实现差异 |
| [language-matrix.md](language-matrix.md) | 语言×端矩阵、SDK 与部署解耦、三内核、实施顺序、风险 |
| [ui-thread-and-shell.md](ui-thread-and-shell.md) | UI 线程投递（替代 AxonMagicGUI）与窗口壳（AxonShell 多宿主） |
| [tools.md](tools.md) | 工具投影层（`@tool` / `ToolRegistry`）与可选 MCP 适配包 |

## 硬约束（不可协商）

1. 一套语义：控制器注册与生命周期、Proxy 语义、双端 async、编解码、错误类别、事件、多窗口绑定，在所有宿主上行为一致。
2. 宿主之间，差异只允许出现在 `caps` 与 `session` 两个维度；不允许以宿主为由改 API 形状（`sync=false` 的 Promise 降级除外，且必须由 caps 声明）。
3. 前端 `core-js` 只有一份，所有宿主共用；宿主差异由宿主注入的 transport 与 caps 吸收。
4. 语义内核住在宿主里：Rust/Go/C++ 宿主的语义就是对应语言的内核，不是「壳 + Python 语义」；Python 作为业务语言时，与 Node/Go 一样是 sidecar 控制器。
5. 一致性套件是唯一裁判：各份内核、两种部署（进程内 / sidecar）都必须过同一套断言；「不适用」的 caps 断言每宿主显式列出，不许静默跳过。

## 与现有实现的关系

| 现有 | 新角色 |
| --- | --- |
| `hosts/python/axon` | Python 内核 + Python SDK（sidecar 实现）+ 宿主适配层（`hosts/pyside6`、`hosts/pywebview`） |
| `core-js` | 前端与传输层，JSONC 协议不变；新增 `IAxonTransport` |
| `spec/controller.md` | 控制器协议（sidecar 唯一入口），继续演进 |
| `AxonShell` / `AxonMagicGUI` | `AxonShell` 是独立包；`AxonMagicGUI` 归 `axon.hosts.pyside6`（7.0 起不再从 `axon` 顶层导出） |
| `tests/run_web_tests.py` | 一致性套件，扩为「每宿主 × 每部署」跑道 |

## 不在本设计内

- 移动端具体宿主（iOS WKWebView / Android WebView 的打包细节）；
- C++ 宿主内嵌 CPython（决定不做：C++ 宿主下 Python 走 sidecar）；
- 浏览器作为正式宿主（可做，但 queues/caps 另议）；
- 语义内核的 Rust/C++ 内部实现细节（另写实现文档）。
