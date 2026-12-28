## 7.3.0

### 变更：MCP 适配并入主包，`pip install "axon-gui[mcp]"`

- **内置 `axon.mcp`**：MCP 协议、传输、鉴权与审计代码从独立 `axon-gui-mcp` 包移入 `axon.mcp`；安装 `pip install "axon-gui[mcp]"` 即可使用（纯 stdlib，无第三方 MCP 依赖）。
- **入口**：新增 `axon-gui mcp --app myapp:Files --transport stdio`；原 `axon-gui-mcp` 命令保留；HTTP token 默认位于 `$XDG_CONFIG_HOME/axon-gui-mcp/token`（0600）。
- **移除**：不再发布独立 `axon-gui-mcp` 包与 `mcp/` 目录；`axon-gui` 默认安装仍不含 Qt/pywebview 宿主依赖。

### 验证

- 本机（Linux，Python 3.12）：`hosts/python/tests/test_tools.py` 10/10、`hosts/python/tests/test_mcp.py` 11/11；`mypy --strict`（含 `axon.mcp`）、`pyright` 0 错误；`axon-gui mcp` stdio 冒烟通过；既有测试全过。

## 7.2.0

### 新增：控制器工具投影层与可选 MCP 适配包

- **`@tool` + `ToolRegistry`**（`axon.tools`，零依赖）：控制器方法加 `@tool` 即可投影为工具——id、参数 JSON Schema、描述与 MCP 注解从签名/类型注解推导；支持分组过滤、参数校验、同步/异步调用、超时、取消、进度（`ToolCallContext`）、输出截断与 `ToolResult.structured`。
- **可选 MCP 包 `axon-gui-mcp`**（`mcp/`，独立发行）：`tools/list` / `tools/call`、`initialize`、取消与进度通知、`notifications/tools/list_changed`、JSONL 审计；stdio 与本地 HTTP（强制 Bearer token、默认 127.0.0.1）；`dangerous=True` 的工具默认拒绝，可显式 `--dangerous-policy allow`。
- **CLI**：`axon-gui-mcp --app myapp:Files --transport stdio`（`--app` 支持控制器实例、类、列表、工厂或 `ToolRegistry`）；HTTP 默认 token 存于 `$XDG_CONFIG_HOME/axon-gui-mcp/token`（0600），不打印。
- **边界**：核心 `axon` 不依赖 MCP；MCP 包不依赖 PySide6；包名因 PyPI 上 `axon-mcp` 已被无关项目占用而改用 `axon-gui-mcp`。

### 验证

- 本机（Linux，Python 3.12）：`hosts/python/tests/test_tools.py` 10/10、`mcp/tests/test_mcp.py` 11/11；`mypy --strict`（`axon.tools` 与 `mcp/axon_gui_mcp`）、`pyright` 0 错误；CLI stdio 冒烟通过；既有 `tests/test_*.py` 全过。

## 7.1.1

### 修复：Vite 插件与 `axon-gui types` 的自动生成死循环

- **Vite 插件忽略自身产物**：`axon-gui/vite-plugin` 监听文件变化时跳过生成器写出的 `axon.generated.ts`、`js_controllers.py`、`axon_generated.rs`、`axon_generated.go`，不再触发下一轮生成。
- **CLI 不重写未变文件**：`axon-gui types` 在非 `--check` 模式下对比已有内容，未变化时保留文件不写入，避免改 mtime 导致开发服务器反复触发。

### 验证

- `python3 hosts/python/tests/test_typecodegen.py`、`test_typecodegen_langs.py` 通过；修复后在 pywebview-vanilla 模板启动 Vite 实测：删除生成物后只写入一次（修复前 8 秒内触发 30 次写入）。

## 7.1.0

### 新增：`axon-gui types` 覆盖 Rust / Go 控制器，并生成多语言前端调用客户端

- **四向生成**：Python 控制器（`@AxonController`）、Rust 控制器（`#[axon_controller::controller]` / `#[axon::controller]`）与 Go 控制器（`axonmygo.New` 注册的结构体）合并生成 `web/src/axon.generated.ts`；前端 `AxonController.register` 生成的控制器按项目宿主同时生成 Python（`controller/js_controllers.py`）、Rust（`src-tauri/src/axon_generated.rs`）或 Go（`host/axon_generated.go`）强类型调用客户端。
- **自动探测与 CLI**：`axon-gui types` 不带参数时按项目目录自动探测（`controller/` / `src-tauri/src` / `host/` / `web/src`）；`--only auto|ts|py|rust|go|both|all` 选择方向；新增 `--rust-source` / `--go-source` / `--rust-out` / `--go-out` / `--go-package`；`--js` 可省略。
- **生成物路径**：Rust 默认 `src-tauri/src/axon_generated.rs`（`main.rs` 加 `mod axon_generated;`），Go 默认 `host/axon_generated.go`（`package main`，依赖 `sdk/go` 的 `JSCall/JSGet/JSSet`）。
- **模板**：13 套模板统一提供 `npm run types` / `npm run types:check`，删除过时的 `web/src/axon.d.ts`；Tauri 模板读 Rust 控制器，MyGo 模板读 Go 控制器，CI 增加 `types:check`。
- **文档**：`AxonDocs` 的中英「类型生成」页重写为四向生成表与宿主标签说明。

### 验证

- 本机（Linux，Python 3.12，Go 1.27.5）：`unittest` 24/24（含 `test_typecodegen.py` 与 `test_typecodegen_langs.py`）；`mypy --strict`（38 文件）、`tools/typecheck_hosts.py`、`pyright` 0 错误；`npx tsc --noEmit` 与 `npm run build` 通过（dist 指纹 3.1.0）；临时 Tauri / MyGo 模板中生成的空客户端与含前端控制器的客户端分别通过 `cargo check --offline` 与 `go build`。

## 7.0.0

### 破坏性变更：Python 分发根迁到 `hosts/python`，Qt 入口归位 `axon.hosts.pyside6`

- **目录布局**：Python 运行时发行包从 `core-py/` 整体迁到 `hosts/python/`（`pyproject.toml`、`uv.lock`、`axon/`、`tests/`、`benchmarks/`、`README.md`）。PyPI 包名与导入路径 `axon` 不变；`pip install "axon-gui[qt]"` / `[webview]` 用法不变。
- **Qt 专用入口**：`AxonGUI`、`AxonGUIOptions`、`AxonMagicGUI` 不再从顶层 `axon` 导出，也不保留兼容 shim；`axon.AxonGUI` / `axon.AxonMagicGUI` 会抛出带迁移目标的 `AttributeError`，请改用 `from axon.hosts.pyside6 import AxonGUI, AxonGUIOptions, AxonMagicGUI`。`AxonMagicGUI` 与 PySide6 宿主同包发布，不另开仓库。
- **Qt 实现归位**：`AxonEngineView`、`AxonEnv`、`AxonPYCallQt`、`AxonJSCallHandler` 与 `magicgui.py` 只存在于 `hosts/python/axon/hosts/pyside6/`；跨窗口处理器 `AxonCrossCallHandler` 下移到宿主无关的 `hosts/python/axon/AxonCrossHandler.py`。
- **前端与 JS API**：`axon-gui` npm 包版本随 Python 主版本号对齐为 `3.0.0`，JS API 无破坏性变化；Python 包与 npm 包继续同批发布。
- **工程与 CI**：工作流、发布脚本、typecheck、文档与 `axon-gui init` 的 vendor 逻辑全部改到新路径；`axon-gui init` 生成的工程继续从 `hosts/python/axon` vendor 运行时。

### 验证

- 本机（Linux，Python 3.12，PySide6 6.11.1，xvfb）：`unittest` 16/16；`tests/run_web_tests.py` 76/76；`run_multi_window_tests.py` 42/42；`run_resilience_tests.py` 20/20；`run_media_tests.py` 11/11；`run_window_visibility_test.py` 6/6；`run_pywebview_host_tests.py` 18/18；pywebview 冒烟 15/15；`run_host_caps_tests.py` 4/4；`mypy --strict`（33 文件）、`tools/typecheck_hosts.py`、`pyright`（0 错误）与 `npx tsc --noEmit` 通过；`uv build` 的 7.0.0 wheel 在无 PySide6 环境可导入 `axon`、`axon.hosts.pywebview`，顶层 `AxonGUI` 导入被拒绝；`npm run build` 产出带 3.0.0 指纹的 dist。

## 6.0.20

### 变更：Qt 不再是默认依赖，按宿主装 extra

- **依赖拆分**：`axon-gui` 的 `dependencies` 现为空——`pip install axon-gui` 不再强制拉 `PySide6`。Qt 宿主用 `pip install "axon-gui[qt]"`（`PySide6>=6.7,<7.0`），pywebview 宿主用 `pip install "axon-gui[webview]"`（`pywebview>=6.2`）。`axon-gui` CLI、Python 内核与 `axon.hosts.pywebview` 在无 Qt 环境下可导入与运行。
- **CLI 生成工程**：`axon-gui init` 生成的 PySide6 模板请求 `axon-gui[qt]`，pywebview 模板请求 `axon-gui[webview]`；随项目 vendor 的运行时同样拆成 `qt` / `webview` extras，并补上 `axon.hosts` 的复制（修复 pywebview 模板在生成的工程里 import 不到 `axon.hosts.pywebview`）。
- **CI / 发布说明**：工作流与验证台改为按宿主装 extra（Qt 作业 `uv sync --extra qt --extra dev`，pywebview 作业 `-e "core-py[webview]"`），release 说明给出 `[qt]` / `[webview]` 两种安装命令。

### 验证

- 本机（Linux）：`python -m unittest tests.test_cli_packaging` 2/2；`uv build` 的 wheel 在无 PySide6 环境可导入 `axon`、`axon.cli` 与 `axon.hosts.pywebview`；`tests/run_web_tests.py` 76/76、`run_multi_window_tests.py` 42/42、`run_resilience_tests.py` 20/20、`run_media_tests.py` 11/11；`mypy --strict` 与 `typecheck_hosts.py` 通过；`npx tsc --noEmit` 与 `npm run build` 通过。

## 6.0.19

### 新增：MyGo（Go）宿主——第五个宿主，Go 进程内控制器

- **Go 内核（`sdk/go`）**：新增 `Host`（`NewHost` / `NewHostWithCodec`、`Register` / `RegisterServer`、`DispatchLine` / `DispatchLineFor`、`Hello`、`SpawnRemote`），控制器用 Go 接口（`Server`：`Name` / `Methods` / `Props` / `Get` / `Set` / `Call`）或反射结构体注册（`ServerOf`，方法名 `lowerFirst`）。新增 `JSCall` / `JSGet` / `JSSet` / `InstallJS`（宿主调前端）、`CodecEncode` / `CodecDecode`（gzip，≥256KB，含 `__axon_gz` 转义）、`SpawnRemote`（进程外控制器），错误形状与 Python/Rust 内核一致（`pythonCompat` 翻成 Python 文案）。
- **MyGo 宿主（`hosts/go/mygo`）**：MyGo 窗口 / 事件循环 / 协议接入——`open_window` / `windows` / 窗口控制 9 种操作与 11 字段窗口状态、`screens`、跨窗口 `AxonCross`（`windows` / `call` / `broadcast` / `emit`，含未就绪立即失败语义）、`AxonEvent` 与 `AxonStore`、`AxonHost` / `AxonHost.Command` 服务、`axon://` 资产与 Range（206/416/后缀 seek）、`loadFailed` 事件与 `last_load`、`AxonEnv.ready` 就绪跟踪、页面加载后注入 `window.__axonHostEnv`。
- **前端传输 `MyGoTransport`（`core-js/lib/hosts/mygo.ts`）**：`window.mygo.call("Axon.Handle", rawJSON)` 上行，`window.__axonSignal` / `window.__axonInbound` 下行；`index.ts` 导出。
- **验证台与示例**：`hosts/go/mygo/cmd/axon-mygo` 示例（`Greeter` + `AXON_TEST_CONTROLLER=1` 验证控制器：`AxonEvent` / `PYAxonStoreSyncManager` / 资产 / 大属性 / 编解码等）；`core-py/tests/web/index_mygo.html`（`AXON_VERIFY=1`，53 条零跳过，与 Tauri 同一套断言）；`AXON_MYGO_SECOND=1` / `AXON_MYGO_BAD=1` 开第二 / 失败窗口；`AXON_VERIFY_JS` 可替换验收脚本。
- **测试**：`sdk/go/host_test.go`（编解码、Host 分派、pythonCompat 错误文案）与 `hosts/go/mygo/host_test.go`（env JSON、反射控制器、资产 Range 206/416/后缀、load 结果）；CI 新增 `go-host`（Ubuntu xvfb 冒烟 + 53 条验证台）、`go-host-windows`（WebView2 冒烟 + `verify_once.js`）、`go-host-macos`（WKWebView 冒烟），`go-sdk` 作业加 `go test`。
- **能力边界**：`Axon.caps` 声明 `window.control`、`asset`、`scheme.range`（有显示器时 `window.screens`，压缩可用时 `codec`）；不声明 `window.multi`、`window.frameless`、`window.drag`、`window.menu`、`tray`、`renderCrash` 与同步调用；窗口只能由宿主创建（`AXON_MYGO_SECOND=1` 开第二个）。
- **文档**：`docs/design/host-protocol.md` 新增 §12 Go/MyGo 宿主，`docs/design/language-matrix.md` 升 v0.3（MyGo 套餐与 Go 内核），`hosts/README.md`、`spec/adding-a-host.md`、`README*.md`、`AxonDocs/web/guide/hosts.md` 与英文页同步 MyGo 列。

### 验证

- 本机（Linux，Go 1.27.5，xvfb）：`/opt/go1.27.5/bin/go test ./...`（`sdk/go` 3 条、`hosts/go/mygo` 2 条）通过；`go vet ./...` 通过；`go build` 成功；冒烟 `SMOKE PASS`；MyGo 验证台 **53 / 53**、0 跳过；`npx tsc --noEmit` 通过；`unittest` 14 条、`run_web_tests.py` 76/76、`run_multi_window_tests.py` 42/42、`run_resilience_tests.py` 20/20、`run_media_tests.py` 11/11、`run_host_caps_tests.py` 4/4、`mypy --strict`、`typecheck_hosts.py` 均通过。

## 6.0.18

### 变更：未就绪窗口的跨窗口调用改为立即失败、三宿主文案统一

- **立即失败，不等超时**：窗口创建后页面还没完成 `AxonInit()` 时，`AxonCross.call` / `AxonCross.emit_to` / 宿主侧 `runtime::call_js` 等定向调用立刻失败，不再等 `timeout` 或报模糊的 `cross_call_failed`。新错误类 `AxonWindowNotReadyError`（`code="WINDOW_NOT_READY"`，继承 `AxonNotConnectedError`），文案 ``窗口 `x` 还没有就绪（页面还没有完成 AxonInit）``；Python 导出 `AxonWindowNotReadyError`，Rust 宿主 `InvokeError` 的类型名同。
- **广播与事件**：`broadcast` 对未就绪窗口逐窗口返回 `{web, ok: false, error: "AxonWindowNotReadyError: …"}`，不拖其它窗口；`emit` 跳过未就绪窗口不计数；pywebview 的广播结果键由 `webName` 改为 `web`（与 Python / Rust 宿主一致）。
- **不存在的窗口文案统一**：不存在或已关闭的窗口调用报 `AxonNotConnectedError`，文案 ``web `x` not found``（宿主侧 `窗口 x 不存在`）。
- **就绪标记**：Qt / pywebview 走 `AxonGUI._js_ready`（`AxonEnv.ready` 置位，`loadStarted` / 崩溃清零）；Tauri 宿主在 `Cross` 里按 label 记录（3 宿主同语义）。
- **设计文档**：`docs/design/host-protocol.md` §5.3。

### 验证

- 本机（Linux）：`python -m unittest discover -s core-py/tests -p 'test_*.py'` 通过（新增 4 条）；`xvfb` 下 `tests/run_multi_window_tests.py` 42/42（新增 5 条 not-ready）；`tests/run_pywebview_host_tests.py` 18/18；`tests/run_web_tests.py` 76/76、`run_resilience_tests.py` 20/20、`run_media_tests.py` 11/11、`run_host_caps_tests.py` 4/4；`cargo test -p axon-tauri-host --lib` 8/8；`tools/typecheck_hosts.py`（mypy --strict）通过；`core-js` 的 `npx tsc --noEmit` 通过。

## 6.0.17

### 修复：Windows 上验收脚本被注入两遍（自检并发跑两个循环）；Windows 资产请求 404

- **同一文档只启动一个验收循环**：Windows 上 `on_page_load(Finished)` 会对同一文档再触发一次；`VERIFY_SCRIPT` 现在带 `window.__AXON_VERIFY_STARTED` 守卫，第二次注入直接返回，不再有两个轮询并发调用 `window.__axonVerify()`（此前在 AxonDocs 的 Windows 客户端上表现为示例卡只读到一条消息、正在执行的卡被跳过）。
- **`setup` 不再对已在目标 URL 上的窗口 `navigate`**：WebView2 对同 URL 导航也会再触发一次 `Finished`；窗口当前 URL 已等于目标地址（例如 `tauri.conf.json` 窗口 `url` 写 `index.html` 的应用）时直接跳过。
- **Windows 资产 URL 两种写法都认**：wry 会把 `http://axon.localhost/asset/…` 还原成 `axon://localhost/asset/…` 再交给协议处理函数；`assets::token_from_url` 现在也接受这一形态（此前 Windows 上 `axon://` 资产请求全部 404，文档站「二进制走 URL」只取到 9 字节错误正文）。
- **测试**：`assets.rs` 新增两条单元测试（Windows 还原形态的 token 解析与 `serve`）；新增 `hosts/rust/tauri/tests/verify_once.js`，`tauri-host-windows` 作业以 `AXON_PAGE=index.html` 回归「`window.__axonVerify` 同一文档只被调用一次」；`tauri-host` 作业新增 `cargo test -p axon-tauri-host --lib`。
- **设计文档**：`docs/design/host-protocol.md` §11（资产 URL 两种形态、验收脚本同文档只跑一次）。

### 验证

- 本机（Linux）：`cargo test -p axon-tauri-host --lib` 4/4；`cargo fmt --all --check` 净；`cargo clippy -p axon-tauri-host --all-targets -- -D warnings` 净；xvfb 下 `AXON_PAGE=index.html AXON_VERIFY=1 AXON_VERIFY_JS=hosts/rust/tauri/tests/verify_once.js` → `VERIFY PASS`。

## 6.0.16

### 新增：Tauri 宿主补齐 Rust 侧运行时服务（窗口 / 跨窗口 / 事件 / Store）

- **`axon_tauri_host::runtime`**：给 Rust 控制器用的宿主服务——`windows()` / `has_window()`、`open_window(label, page, title, w, h)` / `close_window(label)`（切回主线程建窗/关窗）、`call_js` / `call_js_with_kwargs` / `get_js` / `set_js`（调指定窗口的 JS 控制器，阻塞到回包或超时）、`broadcast_js`（返回逐窗口 `{web, ok, value|error}`）、`emit` / `emit_to`（向网页推 `AxonEvent`）、`run_on_main_thread` / `is_main_thread` / `main_label`。
- **`axon_tauri_host::store`**：Rust 控制器与 JS `AxonStore` 共用同一张表——`createStore` 登记窗口、`set` 写表并推 `setFromPeer` 给持有窗口（不循环）、`read` / `write` 给控制器用。原 `test_controller` 里的私有 store 表迁到这里。
- **`axon_tauri_host::events`**：`events::on(event, listener)` 接收 JS `AxonEvent.dispatchPYEvent` 发来的事件（与 Python `AxonEvent.add_listener` 同义）。
- **主窗口名可配 / 自动识别**：`AXON_MAIN_LABEL` 指定主窗口（默认 `main`，没有 `main` 时取第一个非 `second` / `bad` 的窗口）；`js::install` 只装在主窗口上，`web_name` 取窗口 label。
- **运行时新建的窗口**自动登记进跨窗口表并在 `on_page_load` 注入 `window.__axonHostEnv`（此前 `cross_open` 开的窗口不在 `AxonCross.windows()` / `emit` 里）。
- **`AXON_VERIFY_JS=<文件>`**：`AXON_VERIFY=1` 时在页面加载后先注入应用自己的验收脚本（由它定义 `window.__axonVerify()`），再由宿主轮询并 `axon_verify_done` 退出。
- **修 Windows 上的资产 URL**：`assets::from_bytes` / `from_file` 返回的 URL 在 Windows 上改为 `http://axon.localhost/asset/<token>/<name>`（WebView2 把自定义 scheme 映射为 `http://<scheme>.localhost`），其余平台仍为 `axon://asset/…`。
- **设计文档**：`docs/design/host-protocol.md` 新增 §11「Rust 宿主运行时服务」。

### 验证

- Tauri 宿主验证台（Linux xvfb，`index_tauri.html`）：53/53、0 跳过；`cargo test -p axon-tauri-host` 2/2；`cargo clippy -p axon-tauri-host --all-targets -- -D warnings` 净；`cargo build -p axon-tauri-host` 净。
- AxonDocs 的 Rust 客户端用这套服务跑完整套文档示例（Linux Tauri 客户端 xvfb，`AXON_VERIFY_JS=scripts/verify_tauri.js`）：13 页 35 张示例卡全过，`VERIFY PASS`。

## 6.0.15

### 新增：pywebview 宿主补齐窗口壳原语（S4）

- **窗口控制**：`window_control` 从 5 种操作扩到 24 种（`minimize` / `maximize` / `restore` / `toggle_maximize` / `fullscreen` / `toggle_fullscreen` / `close` / `close_guard` / `confirm_close` / `always_on_top` / `set_title` / `show` / `hide` / `move_to` / `resize_to` / `move_by` / `set_bounds` / `center` / `activate` / `set_min_size` / `set_resizable` / `set_opacity` / `begin_system_move` / `system_menu`）。`flash` / `skip_taskbar` / `set_max_size` 抛 `AxonCapabilityError`；`begin_system_move` / `system_menu` 返回 `False`（壳走 JS 兜底）。`window.drag` / `window.menu` / `tray` 不声明，caps 仍为 6 项。
- **窗口状态**：`window_state` 11 字段同形；GTK 上 `minimized` / `maximized` / `fullscreen` 由 Gdk 状态读回，其他后端用事件 + 控制操作跟踪；`focused` 恒为 `None`（后端没有焦点读回）；未知窗口的 `window_control` 也抛 `AxonNotConnectedError`（此前静默返回）。
- **宿主事件**：`windowState`（60ms 合并）、`windowCloseRequested`（关闭守卫拦截）、`windowClosed`；`close_guard` / `confirm_close` 在 pywebview 上生效。
- **`run_on_ui`**：GTK 走 `GLib.idle_add`、WinForms 走 `native.BeginInvoke`，UI 线程内联；Cocoa 等没有投递入口的平台跨线程调用抛 `AxonNotConnectedError`。
- **修 pywebview 关窗挂死**：`js_bridge_call` 的线程在 api 回调返回后还要 `evaluate_js` 回包，GTK 窗口销毁后该调用永不返回。现在宿主在关闭序列里等前端 api Promise settle（`window.__axonHandleReplies` 计数）再 `window.destroy()`，关窗期间 `_push` 跳过 `evaluate_js`。
- **设计文档**：`docs/design/host-protocol.md` §7/§10、`docs/design/ui-thread-and-shell.md`（S4 进度）、`docs/design/transport.md` 更新；`hosts/python/host.py` 注明 pywebview 的观测口径。

### 验证

- 本机（Linux offscreen，真 WebEngine）：前端验证台 Qt 76/76、pywebview 74/74（`py/magic_gui*` 是 Qt 专属，不在 pywebview 跑）；多窗口 37/37；崩溃断线 20/0；媒体 11/0；宿主 caps 契约 4/0；pywebview 宿主分派 18/0；pywebview 真实窗口冒烟 15/15。
- `AxonShell`：Qt `tests/verify.py` 24 条（原生菜单 1 条 SKIP：非 Windows）；新增 `tests/verify_pywebview.py` 29/29（真实 WebKitGTK + openbox）。
- `mypy --strict` 26 文件净、`tools/typecheck_hosts.py` 31 文件净、`pyright` 0 errors、`tsc --noEmit` 净。

## 6.0.14

### 修正：宿主能力声明与 `window_state` 对齐（三宿主）

- **删除 Tauri 的 `window.state` cap**：它与 `window.control` 重叠、无消费方、不在 caps 词表里；窗口控制与状态统一由 `window.control` 覆盖。Tauri 验证台的期望集同步（`need` 不再含它）。
- **`window_state` 三宿主同形**：字段统一为 `visible` / `minimized` / `maximized` / `fullscreen` / `focused` / `alwaysOnTop` / `resizable` / `x` / `y` / `width` / `height`，观测不到的为 `None`；未知窗口抛 `AxonNotConnectedError`。
  - pywebview：去掉非契约的 `exists`、`on_top` 改名 `alwaysOnTop`、补 `resizable`；未知窗口从返回 `{"exists": False}` 改为抛 `AxonNotConnectedError`。
  - Tauri：`on_top` 改名 `alwaysOnTop`、补 `resizable`、去掉冗余的 `scale`（缩放倍数在 `screens()` 里给）。
- **caps 词表**：`tray` 进固定词表（11 个）；Qt / pywebview 不声明它（caps 契约测试与 pywebview 宿主冒烟断言 `"tray" not in caps`）。Tauri 的条件声明 `tray` 不变。
- 设计文档 `docs/design/host-protocol.md` §7 扩成三宿主（Qt / pywebview / Tauri 2）能力矩阵并写清 `window_state` / `screens()` 字段；`spec/adding-a-host.md` 词表同步；`ui-thread-and-shell.md` 的托盘 token 改为 `tray`。

### 验证

- 本机（Linux offscreen，真 WebEngine，`axon-gui` 6.0.14）：前端验证台 76/76、多窗口 37/37、崩溃断线 20/0、媒体 11/0、caps 契约 4/4、pywebview 宿主 15/15；`mypy --strict` 31 files 净。
- Tauri 宿主验证台（Linux xvfb）：53/53、0 跳过（`window/state_geometry` 改断言 `alwaysOnTop` / `resizable`，`__axonExpectedCaps` 去掉 `window.state`、`forbid` 扩为 frameless/drag/menu/renderCrash）；`cargo build --release` 净。

## 6.0.13

### 新增：Tauri 宿主对齐 Python 宿主

- **`axon://` 资产**：Tauri 宿主支持 `AxonAsset`（内存/磁盘文件）与 `axon://asset/<token>/<name>`，含 Range（206 部分内容、416 越界）；新增 `asset`、`scheme.range` caps。
- **窗口信息**：`window.screens`（含工作区）、`window_state` 补几何字段、`loadFailed` 事件与 `last_load` 记录（加载失败不再被当成已就绪）。
- **错误文案**：与 Python 宿主一致（`RuntimeError: Property … of Controller … of Web … not found` / `Controller … of Web … not found`，`detail` 带 `Traceback` 首行）；翻译放在宿主分派出口，Rust SDK 的协议错误保持内核原文（conformance 不变）。
- **验证台**：Tauri 宿主跑同一份前端验证台，53/53 零跳过（新增 `window/screens`、`window/state_geometry`、`load/last_load`、`load/last_load_failed`）。

### 依赖

- core-js 开发依赖：`@types/node` 26.6.12、`vite` 8.4.2。

### 验证

- 本机（Linux offscreen，真 WebEngine）：前端验证台 76/76、多窗口 37/37、崩溃断线 20/0、媒体 11/0。
- Tauri 宿主验证台（Linux xvfb）：53/53、0 跳过；Rust SDK conformance 单控制器 22/0、多控制器 27/0；`cargo clippy -D warnings` 净；`mypy --strict` 31 files 净、`tsc --noEmit` 净。

## 6.0.12

### 新增：窗口壳原语（Qt 宿主）

- **无边框窗口**：`AxonGUIOptions.frameless` 设 `FramelessWindowHint`，`resize_border` 设可缩放边框宽度；以前只有 pywebview 宿主能建无边框窗口。
- **自绘标题栏拖动区**：`set_drag_regions` + Windows `WM_NCHITTEST`（`HTCAPTION`）；`window.drag` 回到 Qt 宿主 caps。
- **原生菜单**：`popup_menu` / `close_menu` / `system_menu`（`QMenu`，选中项以 `windowMenu` 事件回传）；`window.menu` 回到 Qt 宿主 caps。
- **`window_control` 扩到 27 种操作**（`set_title` / `set_min_size` / `set_max_size` / `set_resizable` / `show` / `hide` / `activate` / `center` / `set_bounds` / `move_to` / `resize_to` / `move_by` / `close_guard` / `confirm_close` / `begin_system_move` / `system_menu` 等），`window_state` 补 `alwaysOnTop` / `resizable`，`screens()` 补工作区（`workX` / `workY` / `workWidth` / `workHeight`）。
- **宿主事件**：`windowState`（60ms 合并）、`windowCloseRequested`（关闭守卫拦截）、`windowMenu`（菜单选中）、`windowClosed`（窗口已关）。
- `AxonHost.register_controller(controller, web_name="*", id=None)`：控制器可按窗口注册（`Axon.Window` 按 web_name 注册）。

### 验证

- 本机（Linux offscreen，真 WebEngine）：前端验证台 76/76、多窗口 37/37（新增 `host/frameless-window`、`shell/drag-regions`、`shell/menu-event`、`shell/close-guard`、`shell/close-confirm`）、崩溃断线 20/0、媒体 11/0。
- 宿主 caps 契约 4/4；pywebview 宿主冒烟 15/15；`mypy --strict` 与 `pyright` 0 错。
- `axon-shell` 0.5 的壳自检 24 条全绿（3 条新增：`hostwindow/state` / `hostwindow/maximize` / `hostwindow/close`）。

## 6.0.11

### 修正

- Tauri 宿主在 `AXON_VERIFY=1` 时同时注入 `window.__AXON_VERIFY = true`（setup 与页面加载后各一次）。页面据此触发开窗验收，不依赖打包工具的 `import.meta.env`（Angular 不替换它）。
- `tauri-angular` 模板的 `frontendDist` 指向 `../web/dist/browser`（Angular 的产物结构），此前指向 `../web/dist` 会 404。

### 验证

- 本机 xvfb + WebKitGTK：`tauri-vue` → `VERIFY PASS add=true`；`tauri-angular`（dist/browser + 宿主标志）同路径。

## 6.0.10

### 修正

- **Tauri 宿主加载 Vite 应用**：窗口统一导航到 Tauri 自带的 asset 协议 `tauri://localhost/index.html`（与 IPC 同源，ES module 能加载）。此前模板/应用按配置里的 `axon://` 打开时，WebKitGTK 不加载 module 脚本，页面白屏、`__axonHostEnv` 也拿不到。
- **宿主注入改到页面加载后**：`__axonHostEnv` 与 `AXON_VERIFY` 钩子改在 `on_page_load(Finished)` 注入，不再在 setup 里对尚未导航的窗口 eval（那时注入会随导航丢失）。
- 自定义 `axon` 协议保留为兜底（scheme 内仍带 CORS 头）。

### 验证

- `tauri-vue` 模板本机（xvfb + WebKitGTK）`AXON_VERIFY=1` → `VERIFY PASS add=true`。
- 其余读数不变：web 76/76、pywebview 74/0/0、multi 32/0、resilience 20/0、media 11/0。

## 6.0.9

### 修正

- **PyWebviewHost 资源与控制器**：`open_window` 现在做 `AxonKernel.auto_register` 并合并 `controllerDict`（此前 `PYAxonStoreSyncManager` 这类按类注册的控制器在 pywebview 宿主里不存在）；分派找不到时回退内核注册表。
- **资产接口可移植**：`AxonAsset` 支持 URL 工厂与 `read(token)`；PyWebviewHost 用本机 HTTP 临时端口提供 `/__axon_asset/<token>/<name>`，`pyside6` 与 `pywebview` 的 caps 都声明 `asset`。验证台的资产断言按 `caps.asset` 门控，Linux 与 macOS WKWebView 都是 74/0/0。
- **开窗验收钩子**：Tauri 宿主在 `AXON_VERIFY=1` 时调用页面的 `window.__axonVerify()` 并把结论变成 `VERIFY PASS/FAIL` 与退出码（模板 CI 用）。

### 验证

- 前端验证台：pyside6 **76/76**、pywebview **74/0/0**（Linux 与 macOS 各跑一份）、多窗口 39/0、崩溃断线 20/0、媒体 11/0。
- PyWebview 宿主冒烟 15/15；caps 契约 `pyside6`（11 项）与 `pywebview`（9 项）全绿；Tauri invoke 冒烟 12/12。

## 6.0.8

### 破坏性变更：宿主命名与目录一次到位

- **宿主名统一**：`axon.hosts.qt` → `axon.hosts.pyside6`（`Pyside6Host`、`PYSIDE6_CAPS`），前端 `lib/hosts/qt.ts` → `lib/hosts/pyside6.ts`（`QWebChannelTransport` → `Pyside6Transport`）。三套宿主现在同名同构：`pyside6` / `pywebview` / `tauri`。
- **Rust 宿主变成库**：`hosts/rust/tauri` 拆成 `src/lib.rs`（`axon_tauri_host::builder(controllers, web_root) -> tauri::Builder`）+ `src/main.rs`（示例二进制 `axon-tauri-demo`），模板可以直接依赖它。
- **Rust 工作区上移**：`Cargo.toml` 工作区根移到仓库根，宿主与 SDK 同属一个 workspace；`sdk/rust/axon-controller` 路径不变。
- **caps 对齐**：`pyside6` 与 `pywebview` 都声明 `codec`（实现早就有，声明漏了）；caps 词表补 `codec`。

### 模板

- 模板 id 统一为 `<宿主>-<框架>`：`pyside6-vue` / `pyside6-react` / `pyside6-angular` / `pywebview-vanilla` / `pywebview-vue` / … / `tauri-vue` / `tauri-react` / `tauri-angular`。
- `axon-gui init` 支持旧 id（`vue`/`react`/`angular`/`pywebview`）作为别名；默认模板改为 `pyside6-vue`。


