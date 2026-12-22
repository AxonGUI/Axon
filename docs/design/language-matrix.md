# 语言 × 端矩阵与实施顺序

> 设计稿 v0.3 · 2026-12-21
> 本文定义各套餐的语言归属、SDK 与部署的关系、多份内核的职责、一致性套件的跑道，以及实施顺序与风险。

## 1. 一句话

**宿主 = 后端主语言；进程内控制器 = 宿主语言；其他语言一律 sidecar（现有控制器协议）；前端只有一份。**

## 2. 五套餐

| # | 宿主 | 内核（进程内语义） | 进程内控制器 | 其他语言 |
| --- | --- | --- | --- | --- |
| 1 | PySide6 + Python | Python | Python | Node/Go/C#/Rust/C++ sidecar |
| 2 | pywebview + Python | Python（与 1 共用） | Python | 同上 |
| 3 | Tauri v2 + Rust | Rust | Rust | Python/Node/Go/C#/C++ sidecar |
| 4 | Qt6 + C++ | C++ | C++ | Python/Node/Go/C#/Rust sidecar |
| 5 | MyGo + Go | Go | Go | Python/Node/C#/Rust/C++ sidecar |

- 没有「C++ 宿主内嵌 CPython」这一形态：C++ 宿主下写 Python 业务 = 起 Python sidecar，与 Node/Go 同等待遇。
- 没有「Rust 壳 + Python 内核」的正式形态；3a 的 sidecar 内核只用于 bring-up，不发布。
- 没有「Go 壳 + Python 内核」的形态：MyGo 宿主的进程内控制器用 Go（`sdk/go` 的 `Host` 接口），其他语言走 sidecar。

## 3. 语言 × 端矩阵

| 语言 | 桌面（自宿主） | 桌面（sidecar） | 移动 |
| --- | --- | --- | --- |
| Python | ✅ 1/2 | ✅ 任意宿主 | 嵌入 CPython（仅移动端特例） |
| Rust | ✅ 3 | ✅（SDK 待定） | ✅（进程内，推荐） |
| Go | ✅ 5（MyGo） | ✅（`sdk/go`） | ❌（不支持 fork/exec） |
| C++ | ✅ 4 | ✅（SDK 待定） | ✅（Qt for Android/iOS） |
| Node/C# | ❌ 无自宿主 | ✅（现有 SDK） | iOS 禁止 fork/exec ⇒ 只能 AOT 嵌入，暂不支持 |

移动端的关键约束：iOS/Rust/C++ 宿主可以进程内跑；Python 需要嵌入解释器；Node/Go/C# 需要静态编译或 AOT，不在近期范围。

## 4. SDK 与部署解耦

- **SDK 是「控制器实现」**：Python、Node、Go、C# 四套已发布；Rust、C++ 两套随宿主内核一起做（先进程内，后 sidecar）；Go 的 `Host` 内核也随 `sdk/go` 提供（MyGo 宿主使用）。
- **部署是「控制器怎么连」**：进程内（注册到宿主内核）或 sidecar（stdio，`spec/controller.md`）。
- 同一个 SDK 两种部署必须语义一致：同一控制器在「原生宿主进程内」与「作为 sidecar」下，前端断言逐字节一致。
- sidecar 的代价是一次进程边界：JS → 宿主内核 → stdio → 控制器 → 回程。热路径建议用宿主语言写；文档需标明「哪些调用会跨进程」。

## 5. 内核

| 内核 | 宿主 | 职责 | 现状 |
| --- | --- | --- | --- |
| Python | 1/2 | 注册表、Proxy、编解码、事件、多窗口绑定、控制器协议服务端 | ✅ 现有 `hosts/python`（分发根） |
| Rust | 3 | 同上（语言无关语义重实现） | 未开始 |
| Go | 5 | 同上（`sdk/go` 的 `Host`） | ✅ 6.0.19（`hosts/go/mygo`） |
| C++ | 4 | 同上 | 未开始 |

各份内核共用同一份规范：`spec/controller.md`（sidecar 协议）+ 本目录三篇（宿主/传输/语义清单）。语义清单必须把**行为**写成可断言条目（编解码阈值与转义、Proxy thenable、错误类别、双端 async、事件载荷），而不是函数名。

## 6. 一致性套件（裁判）

1. **每宿主 × 每部署**跑同一套断言：`run_web_tests.py` + `--host qt|pywebview|tauri|qt-cpp` + `AXON_REMOTE_*` 控制器（MyGo 宿主用自带验证台 `index_mygo.html`，同一份前端断言）；
2. **跨语言一致性**：同一 Echo/错误/大参数/属性/事件，在 Python/Rust/Go/C++ 各份实现、进程内与 sidecar 两种部署下，前端断言逐字节一致；
3. **「不适用」显式化**：caps 不支持的断言必须列清单并计为「不适用」，禁止静默跳过；
4. 每个宿主各有一条「失联 → reject」「崩溃 → 事件」「Range → 206/416」断言。

## 7. 包边界与命名

| 包 | 内容 | 依赖 |
| --- | --- | --- |
| `axon-gui` | Python SDK + Python 内核（基础包不装宿主） | 无（按 extras 装宿主：`[qt]` / `[webview]`） |
| `axon-gui[qt]` | PySide6 宿主 | PySide6 |
| `axon-gui-webview` | pywebview 宿主 | pywebview |
| `axon-tauri`（Rust crate + Tauri 插件） | Rust 内核 + Tauri 宿主 | tauri 2 |
| `hosts/go/mygo`（仓库内 Go 模块） | Go 内核（`sdk/go`）+ MyGo 宿主 | `github.com/egoist/mygo`、Go 1.27+ |
| `axon-qt-cpp`（CMake 包） | C++ 内核 + Qt 宿主 | Qt6 |
| `axon-magicgui-qt` | Qt 专用小工具 | `axon-gui[qt]` |
| `axon-shell` | 窗口层（独立包） | `axon-gui[qt]` |

命名规则：宿主包以宿主命名；工具包以工具命名；`axon-gui` 保持「Python SDK + 宿主按 extras 装」的入口语义：基础包 `pip install axon-gui` 不拉 Qt，Qt 宿主用 `axon-gui[qt]`，系统 WebView 宿主用 `axon-gui[webview]`。`axon-hosts` 留在 `axon-gui` 包内（`axon.hosts.*`），不单独发包。

## 8. 实施顺序

| 步 | 内容 | 验收 | 发布 |
| --- | --- | --- | --- |
| 0 | `spec/host-protocol.md` + `IAxonTransport` 抽离 | 现有 72/21/20/11 全绿，行为零变化 | 可发布（内部结构） |
| 1 | Qt 宿主归位；MagicGUI/Shell 迁 extras | 同上 + 「删掉 shell 包也能跑无边框」 | 可发布 |
| 2 | pywebview 宿主（首个换宿主证明） | caps 子集全绿；`sync=false` 文档 | 可发布 |
| 3a | Tauri 宿主 + 临时内核 sidecar | 宿主/caps/崩溃断言；**不发布** | ❌ |
| 3b | Rust 内核 + 进程内 Rust 控制器 | conformance 全绿；删除 3a sidecar 模式 | 可发布 |
| 4 | （可选）C++ 宿主 bring-up | 同 3a | ❌ |
| 5 | C++ 内核 + 进程内 C++ 控制器 | conformance 全绿 | 可发布 |
| 6 | MyGo 宿主 + Go 内核（`sdk/go` `Host`） | 无 GUI 单测 + 真窗口冒烟 + 验证台 53 条（Linux/Windows/macOS） | 可发布（6.0.19） |

- 3a/4 的 bring-up 模式必须写死「默认关闭、不进文档、完成即删」，防止变成第二份语义实现；
- Step 2（pywebview）不在开发机验证：本机系统 Python 3.11、项目要求 3.12，PyGObject 无法跨版本复用；验收放在 CI 的 `ubuntu-24.04`（系统 Python 3.12 + apt `python3-gi`/`gir1.2-webkit2-4.1`）用 xvfb 跑；
- 顺序不可跳：spec 冻结前不开新内核，否则多份一起漂。

## 9. 风险与取舍

1. **多份内核维护**：靠 spec + 双跑道 conformance 钉；任何内核行为变更必须先改 spec 与断言（Go 内核已有 `sdk/go/host_test.go` 与 MyGo 宿主验证台）。
2. **双分发路径**：进程内与 sidecar 的注册/生命周期/崩溃语义要一致，测试覆盖「同一控制器两语言、同一前端断言」。
3. **同步语义传染**：`sync=false` 宿主的应用代码要能接受 `await`；这是唯一会改应用代码的差异，文档必须逐宿主写清。
4. **pywebview 的边界**：无托盘、无崩溃事件、Linux 走 WebKitGTK；它证明「可换」，不适合作桌面主宿主。
5. **sidecar 性能**：非宿主语言的热路径会被 stdio 往返放大；文档给出「把热路径放宿主语言」的建议。
6. **Tauri 打包与签名**：比 PyInstaller 复杂；macOS 公证按现有口径不做。

## 10. 开放问题

- Rust/C++ SDK 是否提供 sidecar 形态（即给其他宿主用），还是只做进程内？
- 浏览器作为正式端时，caps 与 session 如何暴露（`sync=false`、无窗口、无崩溃）？
- iOS 的 Python 嵌入是否值得做，还是「移动端只支持 Rust/C++ 宿主语言」？
- 多窗口下宿主级崩溃的边界（当前假设单窗口崩溃不拖垮宿主）。
