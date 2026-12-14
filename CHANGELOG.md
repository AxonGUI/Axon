## [未发布]

- **移除虚假的 `sync` 能力**：Qt 宿主此前在 `Axon.caps` 里声明 `sync`（同步调用），但框架里从来没有实现——前端→宿主只有 Promise，宿主→前端只有异步的 `js::call`。现在从 `QT_CAPS`、能力词表与契约测试里删除，文档矩阵同步去掉；`caps/qt_active_and_sync` 改为断言 `sync` 既不在 `QT_CAPS` 也不在词表里，防止再被声明回来。

## [6.0.7] - 2026-12-14

- **宿主适配统一目录**：Python 宿主收成包——`axon/hosts/qt/`（含 `magicgui.py`）与 `axon/hosts/pywebview/`，导入路径不变；原生宿主移到 `hosts/rust/tauri/`；前端传输收进 `core-js/lib/hosts/{qt,pywebview,tauri}.ts`。`hosts/README.md` 是索引。
- **新增扩展指引**：`spec/adding-a-host.md`——新增宿主（Python 适配 / 前端传输 / 原生宿主三处成对、caps 纪律、三层验收）与新增语言控制器 SDK（协议形状、一致性套件 22+5 条、CI/文档配套）的完整步骤。
- 行为不变：验证台 76/76、多窗口 32/32、caps 契约 4/4、pywebview 宿主 13/13。

## [6.0.6] - 2026-12-14

- **Tauri 宿主跨平台**：CI 新增 Windows（WebView2）与 macOS（WKWebView）两个开窗冒烟作业，`SMOKE PASS` 在 Linux（WebKitGTK + xvfb）、Windows、macOS 三处各通过一次；Windows 的自定义协议改用 `http://axon.localhost/index.html`，并补上打包资源所需的 `icons/icon.ico`。
- **窗口控制**：宿主命令 `axon_window_control`（`hide`/`show`/`maximize`/`unmaximize`/`fullscreen`/`minimize`/`close`/`focus`）与 `axon_window_state`（`visible`/`maximized`/`fullscreen`/`focused`）；冒烟断言 `hide`→`show` 往返，无窗口管理器的 xvfb 上不依赖最大化。
- **托盘**：宿主启动时尝试创建托盘，成功才在 `Axon.caps` 声明 `tray`；无 appindicator 的 Linux 容器自动降级，不阻塞开窗。
- **打包**：新增 `tauri-bundle` 作业，`tauri build --bundles deb` 产出 `.deb` 并校验；本地产物 3.31 MiB。
- 已知边界：Tauri 仍不支持 JS→宿主同步调用（WebView 的 IPC 是 Promise，主线程不能阻塞），`sync` 不在 caps 里。

## [6.0.5] - 2026-12-13

- **Tauri 宿主支持跨窗口**：`AxonCross.windows()` / `call` / `broadcast` / `emit` 可用。宿主登记窗口表，跨窗口调用经 `__axonInbound` 送进目标窗口，前端回包从 `axon_return` 唤醒等待线程（默认 10 秒超时）。窗口由宿主创建（示例用 `AXON_TAURI_SECOND=1` 开第二个），JS 侧不能自行开窗。
- 冒烟新增四条：`windows()`、跨窗口 `call`、`broadcast`、`emit`（CI 的 `tauri-host` 作业同时开两个窗口）。

## [6.0.4] - 2026-12-13

- **Tauri 2 + Rust 宿主（实验）**：新增 `hosts/tauri`——窗口由 Tauri 提供（WebKitGTK / WebView2 / WKWebView），控制器用 `sdk/rust` 的 `#[axon::controller]` 写在 Rust 里，前端用新的 `TauriTransport`（`invoke("axon_handle")` 上行、`__axonSignal("reply")` 下行）。
- Rust 控制器 SDK 抽出 `Host`：`Host::new(controllers)` / `hello()` / `dispatch_line(line)`，stdio 的 `serve()` 与 Tauri 宿主共用同一套分派；`dispatch_line` 同时接受 stdio 形状（`id/controller/op/name`）与图形宿主形状（`call_id/controller_id/type/prop`）。
- 控制器 → 前端：`axon_controller::js::call(...)`（宿主 `install` 推送、页面回包 `axon_return` 唤醒等待线程，5 秒超时）；`dispatch_line` 放到工作线程，避免控制器等前端时把 IPC 线程卡住。
- **大字符串压缩**：`sdk/rust/axon-controller/src/codec.rs` 与 `AxonCodec.py` 逐条对齐（`__axon_gz`/`__axon_esc`、256KB 阈值、比例 0.9）；`Host::with_codec()` 入参解码、回包编码，Tauri 宿主声明 `caps = ["codec"]`。
- 范围：单窗口、`call` / `get` / `set`、异步回包、双向调用、大字符串压缩；没有同步调用、多窗口、托盘。CI 新增 `tauri-host` 作业（xvfb 开窗冒烟，断言 `SMOKE PASS`）。

## [6.0.3] - 2026-12-12

- **`axon-gui init -t pywebview`**：模板清单里的 `deps` 会写进生成的 `pyproject.toml`（pywebview 模板装 `pywebview>=6.2`，不装 `axon-shell`）。

## [6.0.2] - 2026-12-12

### 修复

- pywebview 的 `window_state` 不再伪造状态：`visible` / `focused` / `minimized` / `maximized` / `fullscreen` 在 pywebview 下返回 `null`（该后端只有几何与置顶可读），此前用 `getattr(..., False)` 回默认值，应用会把「不知道」当成「没最小化 / 没焦点」。Qt 不变，全部可读。
- 测试：`caps_and_frameless` 从未被注册进 `CHECKS`（写成死测试），且它在 fake `webview` 模块被移除后调用 `screens()`；两处都修好，宿主单测 12 → 13。

## [6.0.1] - 2026-12-12

### 新增

- 宿主能力表的契约测试 `tests/run_host_caps_tests.py`：caps 词表固定、两个宿主的集合与文档矩阵精确相等、声明为不支持的操作必须抛 `AxonCapabilityError`。CI 在类型检查 job 里跑。
- 文档「宿主能力矩阵」补「怎么防漂移」一节（中英），给出加能力的顺序：改测试期望 → 改宿主常量 → 改文档矩阵。

### 验证

- 76 / 76 断言、12 / 12 宿主单测、4 / 4 能力契约；mypy 31 文件。

## [6.0.0] - 2026-12-11

6.0 标记的是「宿主可替换」架构落地：同一套前端与控制器，可以在 Qt 宿主和 pywebview
（WebKitGTK / WebView2 / WKWebView）上跑，应用用 `Axon.caps` 判断宿主能力，不再靠猜。

### 新增

- **`Axon.caps`：前端同步读宿主能力表**。后端由 `AxonEnv.caps` 暴露（取活动宿主的
  `caps()`，无宿主时退回 Qt 能力集），前端在通道连上后缓存，`Axon.caps` 返回只读数组，
  老后端读到空数组。纯网页形态下不抛异常——「什么都做不到」就是正确语义。
- **pywebview 宿主**：`axon.hosts.PyWebviewHost`（`register_controller` / `open_window`
  含 `frameless` / `close_window` / `windows` / `eval` / `on` / `off` / `window_control` /
  `window_state` / `screens`），`PyWebviewTransport` 与 `AxonBridge`；三平台各有一条真实
  窗口冒烟（Linux WebKitGTK、Windows WebView2、macOS WKWebView）。
- **加载失败可诊断**：pywebview 打开前探针（`file://` 存在性 / `http(s)` 连通性），失败
  派发 `loadFailed` 且 `host.last_load(name)` 的 `ok=False`；`loaded` 才算 True。

### 修复

- **pywebview 的 `window_control` 静默 no-op**：5 种之外的操作现在抛
  `AxonCapabilityError`，应用能立刻发现「这个宿主做不到」。

### 破坏性变更（与 5.8.17 相比）

- 包版本号对齐：Python **6.0.0**、npm **2.0.0**（`axon-gui`）。5.8.17 已经移除的
  `window.tray` / `window.devtools` / `window.drag` / `set_drag_regions` 在本版继续生效，
  没有恢复；能力表以 `Axon.caps` 为准。

## [5.8.17] - 2026-12-11

能力表收敛：声明了就实现，没实现就不声明。

### 新增

- pywebview 宿主补 `frameless` 透传、`window_state`（几何 + 焦点）、`screens()`。

### 变更

- 移除 `window.tray` / `window.devtools` / `window.drag` 与 `set_drag_regions`：Qt 与
  pywebview 各自缺一半实现，留着只会让应用以为有。扩展路线见 `docs/design/host-protocol.md` §10。
- Qt 宿主的 caps 去掉 `window.frameless`（Qt 侧没有无边框入口）。
- `AxonEnv.caps` 改为取活动宿主的 `caps()`，无宿主时退回 Qt 能力集。

## [5.8.16] - 2026-12-10

### 修复

- **文档里的控制器注册 API 不存在**：C#/Rust 页与两份 SDK README 曾写
  `AxonGUI.remoteControllers(...)`，框架从未提供该方法。统一改为
  `AxonController.register(RemoteController("Echo", …))`。
- **Go 控制器在 stdin 关闭时会吞掉最后一条响应**：`Serve` 直接返回，在途请求的 goroutine
  还没写完 stdio 就退出了。现在等待在途请求结束再返回。
- **单控制器默认路由不一致**：Rust/C# 在请求未带 `controller` 字段时报告空名错误，而
  Node/Go 会落到进程内唯一的控制器。四门语言现在行为一致；多控制器时错误信息改为
  「未指定 controller（进程内 N 个）」。
- **hello 消息去噪声**：Rust/C# 的 hello 曾多带 `"type": "hello"`，与 Node/Go 不一致，已去掉。

### 变更

- 一致性套件新增两条路由断言（`routing/default_controller`、`multi/requires_controller`），
  读数变为单控制器 22 / 22、多控制器 27 / 27，四门语言全部通过。
- 套件自身：`--help` 说明环境变量；启动失败给出可读错误；控制器 stdout 混入非协议输出时
  告警一次后跳过。
- CI：Rust job 增加 `cargo fmt --check`、`cargo clippy -D warnings`；.NET job 用
  `-warnaserror`；Rust 的 `target/`、.NET 的 `bin/`/`obj/` 不再入库。

## [5.8.14] - 2026-12-09

### 新增

- **C# / .NET 控制器 SDK**（`sdk/dotnet/`，.NET 8）：`Controller.Serve(params object[])`
  一个进程挂多个控制器，方法/属性首字母小写、`[AxonName]` 可覆盖，参数类型显式转换，
  关键字参数按参数名绑定，协议级错误统一 `AxonInvokeError`。一致性套件单控制器 21 / 21、
  多控制器 25 / 25（`AXON_CONFORMANCE_PROFILE=csharp`）。CI 新增 `dotnet-sdk` job。

### 变更

- 一致性套件的 traceback 断言按语言放宽（Node 断方法名，其它语言只要求非空），C# 栈帧在
  Release 下会被内联合并。

## 5.8.15

- **新增 Rust 控制器 SDK**（`sdk/rust/`）：`#[axon::controller]` 宏把 `impl` 块生成分发，`#[axon]` 方法、`#[axon(name = …)]` 改名、`#[axon(get = …, set = …)]` 属性读写；`axon_controller::serve(vec![Box::new(Echo::new())])` 起协议入口。单控制器 21 / 21、多控制器 25 / 25 与 Node / Go / C# 一致。

## [5.8.13] - 2026-12-09

### 修复

- **两个 SDK 的协议级错误统一成 `AxonInvokeError`**：Node 以前把
  `method_not_found` / `property_not_found` / `property_is_method` 这类错误报成 `Error`，
  Go 报 `AxonInvokeError` 但 message 里又重复带一遍类型名。现在两边都是
  `type: "AxonInvokeError"`、message 为 `kind: name`（`kwargs_unsupported` /
  `variadic_unsupported` 也归这一类），前端拿到的 `type` 不再随控制器语言变。
- **`set` 的响应统一回 `"value": null`**：Go 以前用 `omitempty` 把 null 整个省略，
  前端读到 `undefined`；Node 是显式 `null`。

### 测试

- 一致性套件加到 21 条（单控制器）/ 25 条（多控制器）：新增 `error/protocol_type`、
  `set/returns_null`，Node 与 Go 各跑一遍全绿；两条断言都做过牙。



### 修复

- **控制器 SDK 设计审查后的语义修正**（Node / Go 各一套，均为「明确报错代替静默行为」）：
  - Node：读不存在的属性报 `property_not_found`（原来静默返回 `null`）；给方法名赋值报
    `property_is_method`（原来把方法覆盖掉）；属性分类改按描述符，不再为了分类执行 getter
    （启动期副作用、getter 抛错都不会再炸掉 hello）；返回值无法序列化为 JSON（BigInt、
    循环引用）报 `AxonEncodeError`（原来进程直接崩）。
  - Go：控制器必须传指针（`&Echo{}`，传值原来会静默改副本）；带 `kwargs` 的调用明确报
    「不支持关键字参数」（原来静默丢弃）；字段与同名方法冲突时 `Serve` 报错（原来方法静默
    覆盖字段）；整数参数收到小数报错（原来静默截断）；`axon:"-"` 可隐藏字段。
  - 两个 SDK 都把 `get`/`set` 的「名字不存在」与「名字是方法」分开报错（原来 Go 一律报
    `method_not_found`）。

### 破坏性变更

- Go `Serve(Shop{})`（值）不再接受，要写 `Serve(&Shop{})`；Go 控制器收到 `kwargs` 会报错。
- Node `await Axon.Ctrl.noSuchProp` 现在抛 `property_not_found`（原来返回 `null`）；
  `Axon.Ctrl.method = x` 抛 `property_is_method`（原来覆盖方法）。SDK 12-08 起才被安装，
  无已知使用方。

### 测试

- 一致性套件加到 19 条（单控制器）/ 23 条（多控制器），Node 与 Go 各跑一遍；
  新增 `error/property_not_found`、`error/set_method`、`call/big_payload`（1 MiB 双向）、
  `call/kwargs`（Node 可用 / Go 明确拒绝）。三条断言都做过牙（去掉对应检查即红）。

## [5.8.11] - 2026-12-09

### 新增

- **协议 v2：一个控制器进程可挂多个控制器**。Node 写 `serve(new Echo(), new Math())`、
  Go 写 `axon.Serve(&Echo{}, &Math{})`，hello 里报 `controllers` 映射，请求带上 `controller`
  字段；宿主仍接受 v1 的进程（旧 SDK 不改也能用）。
- **控制器 SDK 独立成 npm 包 `axon-controller`**（0.1.0）：`import { serve } from "axon-controller"`，
  一致性套件用 `npx axon-conformance`。宿主与前端都不依赖它，纯可选。
- **Node 单文件可执行（SEA）**：`sdk/node/build-sea.mjs` 把控制器与 Node 运行时打成约 121 MB
  的单文件，零参数注册，与 `go build` 的产物同形态；macOS 注入后自动 ad-hoc 签名。

### 破坏性变更

- `axon-gui` 不再导出 `axon-gui/controller`（1.5.9 起）。SDK 从 12-08 起才会被安装到用户项目，
  无已知使用方；迁移只需把 import 改成 `axon-controller`。
- `RemoteController` 的 `id` 可省略：同名控制器取 `__axon_controller_id__` 或类名，
  `AxonController.register` 与 `RemoteControllers` 的 `id` 也随之为可选。

### 测试

- 一致性套件 15/15（单控制器）、19/19（多控制器）；Node、Go、Node SEA 产物各跑一遍。
- 验证台 72/72（单控制器，Python/Node/Go）与 74/74（多控制器，Node/Go）。

## [5.8.10] - 2026-12-09

### 修复

- **一致性套件支持编译好的控制器**：`conformance.mjs` 以前要求命令后面至少带一个参数，
  `node conformance.mjs ./axon-echo` 这种零参数二进制会被当成用法错误直接退出（rc=2）。
  现在只检查命令本身是否存在，参数可空——Go/Rust 这类编译成二进制的 SDK 可以原样验收。

### 文档

- Go 子页补「编译成二进制后注册」的写法（`RemoteController("Echo", "./echo", [])`），
  以及零参数二进制跑一致性套件的命令。

## [5.8.9] - 2026-12-09

### 新增

- **Go SDK**：`github.com/AxonGUI/Axon/sdk/go` —— `axon.Serve(&Controller{})` 即可把
  Go 结构体暴露成 Axon 控制器；导出方法/字段自动登记（首字母转小写、`axon:"名字"`
  可改名），返回 `error` 即前端异常，支持 `string`/数字/`bool`/切片/map 参数转换。
  配套 `sdk/go/echo` 与 CI：`go vet`、`go build`、协议一致性套件，另在 3.14 上把验证台的
  控制器换成 Go 进程跑一遍（同一组 `remote/*` 断言）。

### 测试

- 验证台 72/72（Python echo / Node echo / Go echo 三种控制器各跑一遍）；
  一致性套件 14/14（`AXON_CONFORMANCE_PROFILE=go` 只放宽 traceback 里的方法名形态）。

## [5.8.8] - 2026-12-09

### 新增

- **进程外控制器（协议 v1）**：`axon.RemoteController` 把一个子进程注册成普通控制器——
  `AxonController.register(RemoteController("Echo", "node", ["sdk/node/echo.mjs"]), id="Echo")`，
  前端 `await Axon.Echo.add(1, 2)` 与进程内 Python 控制器完全同语义（方法、async、读/写属性、
  异常、超时、进程退出）。读属性走异步通道，不会在 Qt 主线程上等子进程往返。
- **语言中立的线格式**：`spec/controller-v1.md` 定义 stdio 上的 JSONL 帧、hello 握手、
  `call/get/set` 三种请求与 `ok/error` 响应；协议版本独立于包版本，不兼容才升 2。
- **Node SDK**：`import { serve } from "axon-gui/controller"`（npm 包新增子路径导出），
  类方法自动登记，`this` 绑定、async 返回值、错误 `type/message/traceback` 都已覆盖。

### 测试

- 验证台 65 → 72 条：`remote/*` 七条断言（call / async / slow / 读属性 / 写属性 /
  写后由**远端方法**确认 / 远端异常）。同一组断言可把控制器换成 Node 进程
  （`AXON_REMOTE_ECHO=node`）再跑一遍，证明前端代码零改动。
- SDK 自带一致性套件 `core-js/sdk/node/conformance.mjs`（不依赖 Qt，14 条）；
  牙：去掉 `_dispatch` 的远程分支后 `remote/getVar`、`remote/setVar_visible` 红。

### 文档

- 新增 `spec/controller-v1.md`（线格式唯一来源）。

## [5.8.7] - 2026-12-02

### 新增

- **握手带上协议版本**：后端新增 `AxonEnv.PROTOCOL_VERSION`（当前 `1`）与只读属性
  `supports_protocol_version`；前端握手读它，`0`/缺失视为「老后端」。版本号描述的是**方向表**
  而不是线格式——压缩标记的形状一直没变，变的是「哪些方向用压缩」，所以按线格式编号永远相等、
  等于没装。

### 修复

- **新前端配老后端会发出解不开的压缩块**：以前前端只认 `supports_codec`，5.8.3 及更早的后端
  也会回 `true`，于是「JS 方法返回值」被压缩后发给一个解不开它的后端。现在协议版本 `< 1` 时
  前端不启用压缩、也不补发 `codec(true)`，并在控制台 warn 一次说明版本不一致。
- **回包压缩同样按版本把关**：`_retCodec` 现在要求 `supports_codec_ret` **且**协议版本 `>= 1`。

### 测试

- 验证台 63 → 65 条：`protocol/version_parity`（Python 与 JS 的 `PROTOCOL_VERSION` 必须同值）、
  `protocol/mixed_handshake`（临时把后端伪装成「读不到版本号」，确认前端关压缩且没有补发
  `codec(true)`，恢复后再确认重新开启）。

### 文档

- 新增《前后端版本不一致》一节（中英 `guide/troubleshooting`）：读数是 `0` 时的行为、
  控制台 warn 的形状、以及「不是报错而是大值形状不对」这个症状。

## [5.8.6] - 2026-12-02

### 修复

- **加载失败被当成「加载成功」**：`loadFinished(ok)` 的 `ok` 一直没被接住，页面 404/连不上时
  窗口照样标记为「已加载」，于是症状只剩「通道一直不就绪」，看不出是哪一步。现在记
  `last_load = {"ok", "url"}`，失败时不再标记已加载，并派发 `loadFailed` 事件（载荷含 `webName`、`url`）。
- **崩溃报告缺上下文**：`last_crash` 只有 `status`/`exitCode`/`normal`，多窗口时分不清崩的是谁。
  现在补 `webName` 与 `url`。

- **reject 载荷改成「一行摘要 + 完整 traceback」**：以前 Python 直接把
  `traceback.format_exc()` 送给前端，`e.message` 是一整段以 `Traceback (most recent call
  last):` 开头的多行文本，日志里读不到关键那行。现在首行是 `ValueError: ...` 这样的摘要，
  全文照旧附在下面；前端 `AxonRemoteError.message` 取首行、完整 traceback 放进新增的
  `detail` 字段。

### 测试

- 验证台 61 → 63 条：`js2py/unknown_method`、`js2py/unknown_property`（未知方法/属性必须
  reject 成 `AxonRemoteError`/`REMOTE`，`message` 一行且含 `RuntimeError: Property ... not
  found`，`detail` 里是完整 traceback）。
- 多窗口验证台 18 → 21 条：`load/failure-recorded`、`load/failure-not-ready`、`load/failure-event`
  （开一个必然加载失败的窗口，核对三件事；去掉修复后后两条即红）。

### 文档

- 新增指南页「窗口白屏、崩溃与加载失败怎么查」（中英），把 `last_load` / `last_crash` /
  `loadFailed` / `loadFinished` 四者分工写清。

## [5.8.5] - 2026-12-02

### 修复

- **读属性（`type=get`）的结果既从不压缩、又会被误当压缩块解开**：JS 侧
  `returnReceiverDecoded` 对**所有** resolve 都做解压，而 Python 只有方法调用这一支走了
  `_maybe_encode`，读属性这一支漏了。于是 ①大属性值一直以明文过桥；②属性值恰好是
  `{"__axon_gz": "<合法 base64>"}` 这种单键对象时会被 JS 真的 gunzip，读到的不是原来的对象。
  现在读属性与方法调用共用同一条编码路径。

### 变更

- JS 侧解压失败不再静默：仍原值透传（不让一个坏块打死整条调用），但 `console.warn` 一条，
  排查时能看出「拿到的其实不是原值」。

### 测试

- 验证台 56 → 58 条：`codec/const_parity`（TS 常量与 Python 常量必须同值——行为断言读的是
  Python 自己的常量，JS 侧漂了不会红）、`env/installed_matches_source`（venv 里的
  `axon-gui` 版本必须等于源码版本，防「以为在测新代码」）。
- 验证台 58 → 60 条：`codec/getvar_big_prop`（读属性大值完整）、`codec/getvar_escaped_prop`
  （读属性撞名桶不能被误解压；去掉修复即红）。

## 5.8.3

- `await Axon.<controller>` 不再被 Proxy 的 `then` 噎住（控制器级 Proxy 对 `then` 与 Symbol 返回 `undefined`，`await Axon.Controller` 直接得到它本身；`await Axon.Controller.prop` 的属性语义不变）。

## [5.8.4] - 2026-12-02

### 修复

- **Python 调 JavaScript 时，大参数会以压缩块原样交给用户函数**：≥256KB 的字符串参数自 5.4.3 起
  会被压成 `{"__axon_gz": ...}` 发过去，而前端收包时没有解压，于是用户函数拿到的是那个字典
  （`typeof x` 是 `object`，`x.length` 是 `undefined`）。现在 `AxonPYCallHandler.onCall` 收包先解压，
  位置参数与 kwargs 都覆盖。
- **JS 方法的返回值现在也会压缩**：此前只有「Python 结果」这一个方向压，JS 方法的大返回值一直
  以明文过桥。新增能力位 `supports_codec_ret`——后端声明自己会解返回值（5.8.4 起）才开启，
  与老后端/老前端混用时自动退回明文，不会互相发解不开的块。

### 测试

- 验证台 55 → 56 条：新增 `codec/py2js_large_arg`（Python 传 2MB 参数，JS 侧必须收到字符串）；
  `codec/js2py_return_intact` 从「只验长度完整」变成真断言（漏了 `decode` 会拿到字典）。

# 变更记录

<p align="center"><b>简体中文</b> · <a href="CHANGELOG.en.md">English</a></p>

格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)；版本号语义为
`MAJOR.MINOR.PATCH`。Python 包名 `axon-gui`（模块名 `axon`），npm 包名 `axon-gui`。

## [5.8.2] - 2026-11-28

### 新增

- **Python 3.15 支持**：3.15.2 上实测验证台 49/49、跨窗口 18/18、崩溃恢复 20/20、
  media/Range 11/11，CI 矩阵扩到 3.12 / 3.13 / 3.14 / 3.15。安装元数据不变
  （`>=3.12,<3.16`，上界跟 PySide6 实际发的轮子对齐）。

## [5.8.1] - 2026-11-28

### 新增

- **`axon://` 支持 Range**：`<video src="axon://…">` 能拖进度条、边下边播、断点续传。
  媒体栈发 `Range: bytes=…` 时回 `206 Partial Content` + `Content-Range`；分段本身由
  QtWebEngine 做（它把 reply 的设备 seek 到区间起点、只读区间长度），框架补两处边界：
  越界区间提前 `fail()`（回 `400`，否则 Qt seek 越界会让渲染进程 abort）、后缀区间
  （`bytes=-N`）自己 `seek(start)`。多区间不实现 multipart，按整份回 `200`（RFC 7233 允许）。

### 验证

- 新增 `core-py/tests/run_media_tests.py`（11 条：真 `<video>` 的元数据 / `seekable` /
  跳到 65% / 跳完继续播 + `bytes=0-99` / `1000-1099` / `-50` 的字节核对 + 越界不崩），
  已接进 `ci.yml`（三个 Python 版本）与 `macos.yml`（两个架构）。

## [5.8.0] - 2026-11-27

### 新增

- **崩溃恢复**：渲染进程退出（崩溃 / 被杀）时，挂起的 Python→JS 调用立刻以
  `AxonChannelLostError`（`code = "CHANNEL_LOST"`）收场，不再永远悬着；派发
  `renderProcessCrashed` 事件（载荷 `{webName, status, exitCode, failedCalls, willReload}`），
  默认自动重载页面并在 5 秒稳定后清零崩溃计数。`AxonGUIOptions` 新增 `crash_recovery`
  （`"reload"` 默认 / `"none"` 自己接管）与 `crash_reload_limit`（默认 3 次）。
- **断线语义**：页面卸载（`pagehide` / `beforeunload`）时 JS 侧把在飞的 Promise 全部
  reject 成 `AxonChannelLostError`，通道状态变成 `{connected: false, reason: "page-unloaded"}`。
- JS 侧导出 `AxonChannelLostError`、`markChannelDisconnected()`；Python 侧导出
  `AxonChannelLostError`、`fail_pending_for()`。

### 修复

- 关闭窗口时挂起的调用用 `AxonNotConnectedError` 收场（原来要等 `destroyed`，而
  `processEvents()` 不处理 DeferredDelete，可能永远等不到）。

## [5.7.3] - 2026-11-27

### 新增

- **Python 3.13 / 3.14 支持**：`requires-python = ">=3.12,<3.16"`（上限跟 PySide6 的实际支持面对齐），
  CI 矩阵覆盖 3.12 / 3.13 / 3.14。

### 修复

- **3.14 上关窗口后进程 abort**（`Must be called on Chrome_UIThread; actually called on Unknown Thread`）：
  关掉的窗口只从注册表摘掉、没销毁，`QWebEngineView` 的 C++ 析构等 Python GC，若回收发生在工作线程
  就会在非 GUI 线程调用 Chromium。现在 `closeEvent` 里显式 `setParent(None)` + `deleteLater()`，
  并寄存引用直到 Qt 在主线程发出 `destroyed`。

## [5.7.2] - 2026-11-27

### 变更（依赖）

- `PySide6>=6.7,<7.0`（原来无约束）；`setuptools>=77`；新增 `dev` extra（`mypy>=2.4,<3`）。
- 前端：TypeScript 7 / Vite 8 / vite-plugin-dts 5 / uuid 14；Vite 8 换 rolldown 后不再传递安装
  esbuild，改为显式 devDependency；npm `engines.node >= 20.19`。
- CI：Actions 升到 checkout v7 / setup-node v7 / setup-python v7 / upload-artifact v7 /
  download-artifact v8 / configure-pages v6 / upload-pages-artifact v5 / deploy-pages v5 /
  gh-release v3；`setup-uv` 钉 `v10.4.0`（它没有浮动的 `v10` 主标签）。

## [5.7.1] - 2026-11-26

### 新增

- **`AxonInit()` 返回值加 `mode: "app" | "web"`**：双形态判断从
  `status.ready ? "能用后端" : "纯网页"` 收敛成一行 `if (status.mode === "web")`。
  它只是 `ready ? "app" : "web"` 的糖——要区分「通道通了但对象没齐」的中间态仍看 `connected` / `reason`。
- **`axon-gui types --ts-out`**：TypeScript 输出参数的正名，跟 `--py-out` 对称；
  `--out` / `-o` 保留为同义别名（三个写法产物一致）。

## [5.7.0] - 2026-11-26

### 变更（破坏性，统一两端 API）

- **异常统一成 Error 子类**：JS 侧新增 `AxonError` / `AxonTimeoutError` / `AxonNotConnectedError` /
  `AxonRemoteError`（带稳定的 `code`），`catch (e)` 拿到的永远是 `Error`（以前有几处直接 reject 字符串，
  `e.message` 是 undefined）。Python 侧新增 `AxonError` / `AxonTimeoutError` / `AxonNotConnectedError`，
  `JSRuntimeError` 改为继承 `AxonError`；`AxonTimeoutError` 同时继承内置 `TimeoutError`，老的
  `except TimeoutError` 照样能用。
- **`store.get(name)` 两端同义**：JS 原来返回属性对象、Python 返回值，现在两边都返回**值**；要属性对象（写回用）
  用 `store.prop(name)`。`await store.get(name)` 仍然可用。
- **窗口枚举只留一个入口**：删掉 `AxonGUI.get_web_names()`，用 `AxonGUI.windows()`（`AxonCross.windows()` 同源）。
- **`AxonAsset` 只留类方法**：删掉模块级别的 `asset_url()` / `asset_url_from_file()`，用
  `AxonAsset.from_bytes()` / `AxonAsset.from_file()`。

## [5.6.2] - 2026-11-26

### 变更

- 用正向选择器 **`--only ts|py|both`**（默认 `both`）替代 `--skip-ts` / `--skip-py`。负向开关不扩展：产物
  再多一个就得继续加 `--skip-*`，而 `--only` 是线性的、读起来也直接（「我只要 TS」而不是「我不要 Python」）。
- `--skip-ts` / `--skip-py` 已移除（5.6.x 刚发布、无已知使用者）。等价写法：`--skip-py` → `--only ts`，
  `--skip-ts` → `--only py`。

## [5.6.1] - 2026-11-26

### 修复

- `axon-gui types --skip-ts/--skip-py` 等参数被顶层 argparse 拒掉（`unrecognized arguments`）：`types` 的参数
  现在直接交给生成器自己的 parser，不再两处各维护一份（旧的重复声明也删了）。
- wheel 里没有 `axon/typecodegen/extract_js.mjs`：装出来的包跑 `--js` 会 `Cannot find module`。`package-data`
  补上 `typecodegen/*.mjs`。

## [5.6.0] - 2026-11-26

### 变更

- `axon-gui types` **默认两个方向都生成**：`web/src/axon.generated.ts`（Python 控制器 → TS）与
  `controller/js_controllers.py`（前端控制器 → Python）。之前要 `--js` 才出第二份，容易以为「只有一个方向」。
- 新增 `--skip-ts` / `--skip-py` 只生成一边；`--out` / `--py-out` 仍然用于指定位置。
- 从 `web/` 这类前端目录里运行时，会自动把项目根（上一级有 `controller/` 的那层）当作基准目录，
  所以模板里不需要再传 `--controllers ../controller --out src/...`。
- 前端源码位置也自动探测（`web/src` → `src` → `web` → `app`），找不到时 Python 侧生成一个空存根并在
  stderr 说明，不会静默失败。

### 修复

- 生成 Python 存根时会先把项目根放进 `sys.path`，否则在 `web/` 里跑 `controller` 这个包导入不到。

## [5.5.2] - 2026-11-26

### 修复

- `--controllers` 也接受**文件路径**（`./controller/app.py`）；路径不存在时报明确错误，而不是
  `TypeError: the 'package' argument is required`。
- 没有安装 `typescript` 时的正则退化会**把 `AxonController.register(` 本身当成一个方法**，成员表里多出
  一个 `register("DocsJS", {...}, mirror, payload)` 的假方法。改成 brace/paren 感知的对象字面量扫描，
  现在只出真实成员（含属性与 `async` 方法）。
- Python 存根默认输出从 `controller/js_controllers.pyi` 改成 **`controller/js_controllers.py`**：产物里有
  可执行的 `connect()`，`.pyi` 不会被导入，`from controller.js_controllers import connect` 会 ImportError。

## [5.5.1] - 2026-11-26

### 修复

- `axon-gui types --controllers` 支持**路径**写法（`--controllers ../controller`）。此前只能写模块名，且必须在
  能 import 到它的工作目录里跑；模板与 Vite 插件都在 `web/` 子目录里执行，于是 `types:check` 会失败。
- 生成物不再包含「来源」行（它记录的是相对路径，换个工作目录就变），这样同一个文件可以在仓库根、`web/`、
  CI 里任一处 `--check` 通过。

## [5.5.0] - 2026-11-26

### 新增

- **两端类型自动生成**（`axon-gui types`）：
  - **Python 控制器 → TypeScript**：反射 `@AxonController` 注册的类（类型注解经 `typing.get_type_hints` 求值，支持
    基本类型 / 容器 / `Optional` / `Literal` / `TypedDict` / `dataclass` / pydantic 模型 / `Enum`），
    生成 `AxonRegistry` 与 `declare module "axon-gui" { interface AxonControllers … }`，VS Code 里写前端时
    `Axon.Greeter.greet(` 会直接出参数名与类型。
  - **前端控制器 → Python**：用 TypeScript 编译器 API 读 `AxonController.register("DocsJS", { … })`
    （对象字面量、工厂函数、类实例都支持），生成 `Protocol` + `connect(web_name)` 入口，
    写 Python 时 `api.DocsJS.mirror(` 有补全；项目里没装 `typescript` 时退化为正则（只给方法名）。
  - `axon-gui/vite-plugin`：Vite 插件在 `vite dev` 启动与保存时自动重生成（约 150 ms）；
    `vite build` 不跑（构建不该依赖 Python 环境）。
  - `--check` 只比对不写文件，供 CI 防止生成物漂移。
- `AxonControllers` 作为公开的类型增强点：没有生成物时 `Axon` 仍是 `any`，行为与旧版一致。

### 说明

- 生成器与框架**同仓**发布（不与 `axon-gui` 拆包）：它依赖两端的类型契约（TS 的模块增强点、Python 的注册表语义），
  拆开会出现「生成器/框架/前端包」三方版本矩阵，失败形态是「补全错乱」，比没有更难受。
- 三套官方模板（Vue / React / Angular）都带上了 `npm run types` / `types:check`，
  Vue 与 React 模板还接好了 Vite 插件的自动生成。

## [5.4.7] - 2026-11-26

### 改进

- **类型质量**：整个包在 `mypy --strict` 下**零错误**（此前 164 条），并随包发布 `py.typed`（PEP 561）——
  你在自己项目里 `from axon import …` 时，mypy / pyright 会真的检查我们这边的注解。
- 补全公开 API 的返回类型：`AxonFuture[T]`、`AxonCall.*`、`AxonCross.*`、`AxonStore.*`、`AxonEvent.*`；
  `AxonPYCall.cancel()` 改成 `AxonFuture.cancel()` 的正常实现（不再给 `Future` 实例挂临时属性）。
- 拆出 `AxonController.get_attr()`：读属性（可能不是函数）与取可调用方法分开，
  `get_prop()` 现在会在「不是函数」时给出明确报错。

### 修复

- **`AxonGUI.showEvent` 被定义了两次**（先注册窗口、后派发 `show` 事件），后一个覆盖前一个 ——
  结果是「关掉再 `show()`」的窗口不会再登记回 `AxonGUI.instance_dict`，跨窗口调用会说 web 不存在。
  现在两个动作在同一次重写里完成。
- `WM_NCHITTEST` 之外的两处细节：`QWebEnginePage.acceptNavigationRequest` 接受 `QUrl | str`；
  `createWindow` 的返回类型与父类对齐（Qt 6 允许 `None`）。

## [5.4.5] - 2026-11-25

### 变更（不兼容）

- `AxonAsset.register()` → **`AxonAsset.from_bytes()`**，`AxonAsset.register_file()` → **`AxonAsset.from_file()`**；
  模块级别名改为 `asset_url()` / `asset_url_from_file()`。旧名不再提供（此前只有 5.4.4 一版用过）。
  理由：`register` 与「把对象注册到窗口」（`AxonController.register`）撞语义，而且它描述的是机制不是目的。

### 改进

- **资产自动回收**：`from_bytes()` 的字节默认不占用户手；空闲 10 分钟自动清、字节总量超 256 MB 按最久未用淘汰
  （`AxonAsset.configure(ttl=..., budget=...)` 可调，环境变量 `AXON_ASSET_TTL` / `AXON_ASSET_BUDGET_MB` 同效）；
  `release()` 保留给「现在就要腾出来」的场合。`from_file()` 的资产不计入字节预算。
- `from_file()` 不再把文件读进内存：协议处理器在请求到达时才用 `QFile` 打开并流式交给 Chromium，
  几百 MB 的视频/安装包也不会撑爆内存（文件被移动或删除后该 URL 返回 404）。

## [5.4.4] - 2026-11-25

### 新增

- **二进制/大文件走 `axon://` URL**：Python 侧 `AxonAsset.register(bytes, name=...)` /
  `AxonAsset.register_file(path)` 把字节登记成 `axon://asset/<token>/<文件名>`，前端直接把它给
  `<img src>`、`<video src>`、`fetch()`、`<a download>` —— 数据不经过 QWebChannel，不做 base64。
  实测 1MB 0.003s、2MB 0.083s（走通道 base64 是数百毫秒级）。
  - 自定义协议注册为 `SecureScheme | CorsEnabled | LocalAccessAllowed | FetchApiAllowed`，
    响应带 `Access-Control-Allow-Origin: *`，所以本机页面上 `fetch()` 也能读。
  - `AxonAsset.release(url)` / `clear()` / `count()` 管理生命周期；不释放会留到进程结束。
  - 限制：`QWebEngineUrlRequestJob` 拿不到请求头，**不支持 Range**（视频拖动、断点续传不可用）。

## [5.4.3] - 2026-11-25

### 新增

- **大字符串自动压缩**：跨端传递 ≥256KB 的字符串时，两端自动 gzip + base64（压完更小才用），
  超过阈值的数据在 16MB 档实测从 1.25–1.68s 降到 ~0.42–0.46s。接口不变，超时/异常语义不变。
  两端都声明支持才启用（老版本自动退回原文）。二进制/大文件仍建议走 URL（后续提供）。

## [5.4.2] - 2026-11-25

### 性能

- 请求合并：同一轮事件循环里发出的 JS→PY 调用合成一条消息发过去（9000 个调用从 9000 条消息降到个位数）。
- 回包合并：worker 线程的结果攒到下一轮事件循环一次性回传。
- 接口零变化：每个调用各自 settle，超时与异常语义不变。基准对比见 `core-py/benchmarks/README.md`。

## [5.4.1] - 2026-11-25

### 新增

- **外链交给系统浏览器**：`AxonGUI` 默认拦截 http(s) 外链（`target="_blank"` 也一样），用
  `QDesktopServices.openUrl` 打开，不再把窗口导航走。本机地址（`127.0.0.1` / `localhost` / `::1`）不受影响。
  - 关掉：`AxonGUI(..., options={"open_links_externally": False})`
  - 额外允许某些域名在窗口内打开：`options={"external_allow_hosts": ["my.backend"]}`
  - 顺带支持 `mailto:` / `tel:`。

## [5.4.0] - 2026-11-25

### 变更（破坏性）

- **仓库拆分**：说明书站和项目模板从本仓搬走，框架仓只剩「通道 + 语法糖 + CLI」。
  - 说明书 → [AxonGUI/axongui.github.io](https://github.com/AxonGUI/axongui.github.io)（<https://axongui.github.io/>），
    消费 npm 上的 `axon-gui`，不再吃本仓源码。
  - 模板 → [AxonGUI/templates](https://github.com/AxonGUI/templates)，一套框架一个目录。
  - 本仓的 `docs/`、`template/` 已删除；`https://axongui.github.io/Axon/*` 老地址自动跳到新站。

### 新增

- **`axon-gui init --template`**：Vue 3 / React 19 / Angular 20 三套模板，`--list` 列出全部；
  `--shell` 改成 overlay（覆盖 `main.py` 与 `web/index.html`），不再是字符串替换，加模板不用改核心。
- CLI 从 templates 仓下载模板（可用 `AXON_TEMPLATES_DIR` 指向本地副本），
  仍然把 `vendor/axon-py` + `vendor/axon-core` 一起 vendor 进项目，生成的项目不依赖本仓。

### 修复

- **npm 包的类型文件**：`vite-plugin-dts` 的 `rollupTypes` 会把未从入口导出的内部类型塞进
  `declare module "./AxonChannel"`，导致发布出去的 `dist/index.d.ts` 里 `IAxonChannels` /
  `AxonJSCallHandler` / `AxonPYCall` 无法解析（消费方 `skipLibCheck: false` 直接报错）。
  改成按源码结构出多份 `.d.ts`（npm `1.1.1`）。
- **自定义事件名的类型**：`AxonEvent.addListener("my:event", fn)` 以前会报 `not assignable to keyof AxonEventMap`，
  现在内置事件仍按 map 推导，自定义事件走 `(...args) => any`（npm `1.1.2`）。

## [5.3.6] - 2026-11-25

### 新增

- **跨窗口交互（`AxonCross`）**：一个应用开多个窗口时，窗口之间可以互相调用、广播、发事件。
  - JS：`AxonCross.windows()` / `has(web)` / `web(name)`（`AxonCross.web("charts").Charts.reload()`）/
    `call({web, controller, func, args, kwargs, timeout})` / `broadcast({...})` / `emit(type, ...args)` / `emitTo(web, type, ...args)`。
  - Python：`AxonCross.windows()` / `has()` / `call()` / `broadcast()` / `results()` / `emit()` / `emit_to()`。
  - 所有跨窗口调用经 Python 中转（只有 Python 知道哪些窗口活着）；广播按窗口隔离错误，
    返回 `{web, ok, value?/error?}`；`A → B → A` 这种回头调不会互相卡死。
- `AxonPYCall.call/broadcast` 支持 `timeout`（毫秒），到期抛 `TimeoutError` 而不是一直挂着。

### 修复

- 窗口关闭后会从 `AxonGUI.instance_dict` 摘掉（之前只增不减，跨窗口调用会打到已经不存在的页面；
  现在对关闭的窗口调用会立刻报 `web 'x' not found`），重新 `show()` 会重新登记。
- 跨窗口写共享 Store 现在能真正同步到其它窗口：JS 侧 `store.set()` 改走 Python 的 `set`（由它推给所有窗口），
  原来只更新本窗口缓存，别的窗口读不到。

### 文档

- 新增「跨窗口交互」页（`/examples/multi-window`、`/en/examples/multi-window`），并补 `AxonCross` 两端 API。

## [Unreleased]

## [5.4.6] - 2026-11-25

### 修复

- `axon-gui init --shell` 在入口 HTML 不在 `web/index.html` 的模板上失效（Angular 是 `web/src/index.html`）：
  入口位置改由 `template.json` 的 `web.index` 声明，CLI 按它写入。三套模板的 `--shell` 都已验证。


### 文档

- 侧边栏重排：新增「示例工程」一组放在最后，收录[本说明书](/projects/docs-site)与「双模式」两页；
  「双模式」从「开始」移出（它只是一个用 `AxonInit()` 状态写的 `if`，不是框架能力）。
- 「跨窗口交互」移入「可交互示例」，并把示例里的控制器名（`Series`）与窗口名（`charts`）刻意区分开。
- 「事件」页按方向拆开：**JS 发 → Python 收** 与 **Python 发 → JS 收** 各自成节，不再混写。
- 表格首列给最小宽度，避免被长代码列挤成一字一行。

### 变更

- **axon-shell 0.2.0 只保留「原生那层」**：去掉标题栏、菜单条、窗口按钮样式、主题等纯前端实现，
  也不再随包发 `shell.css`；只提供无边框窗口、拖拽区命中、窗口控制、窗口状态事件与原生菜单桥。
  文档站「自己画标题栏」两页（`/guide/window-chrome`、`/en/guide/window-chrome`）按新口径重写。
- 窗口外观层拆到独立仓库 [AxonGUI/AxonShell](https://github.com/AxonGUI/AxonShell)：`AxonWindow` 与 `examples/shell` 从核心仓移出，核心仓不再包含窗口 chrome。
- JS 调用修正：只有当第一个参数是数组**且**后面还跟着 kwargs/timeout 时，才按 `fn([args], kwargs, timeout)` 打包解释；`fn([{...}])` 现在表示「传一个数组参数」。

### 新增

- **中英双语文档**：文档站改成 VitePress `locales`（根路径简体中文、`/en/` 英文），
  右上角可切换；两套页面共用同一批组件与同一份构建产物，示例 id 一一对应。
  主题新增 `theme/i18n.ts`，按钮、状态条、消息流标题走 zh/en 两套文案。

### 变更

- `docs/verify_docs.py` 把两个英文示例页纳入点击验证（22 个示例），
  `docs/verify_offline.py` 默认中英各查一页（12 项断言）。

## [5.3.5] - 2026-11-25

### 新增

- `axon-gui init <name> --shell`：直接生成「无边框窗口 + 自绘标题栏」的变体——装 `axon-shell`、
  把 `main.py` 换成 `AxonShellWindow`，并在模板里放一条 `data-axon-drag` 顶栏与
  `min`/`max`/`close` 三个窗口按钮。默认模板不变，仍是系统原生标题栏。
- 模板的静态服务会顺带把已安装 `axon-shell` 包里的 `/axon-shell/shell.js` 暴露出来，
  所以无论用不用 `--shell`，页面都能直接 `<script src="/axon-shell/shell.js">`。

## [5.3.4] - 2026-11-23

### 修复

- **打包成 windowed 客户端后页面一片空白**：`sys.stderr` 为 `None` 时静态服务的
  `log_message()` 抛 `AttributeError`，每个请求都断连（`ERR_EMPTY_RESPONSE`）。
  现在日志写入做了空值保护，异常请求返回 500 而不是断开。CI 的 offscreen smoke
  掩盖了这类问题——以后打包改动要在真实桌面跑。
- **客户端窗口大得离谱/出屏**：按 `availableGeometry()` 收进 94% 并居中，取代写死的
  `1280×840`。
- **首次启动慢**：客户端默认改 `--onedir`，不再每次启动解压 200+ MB。

### 变更

- 客户端产物变为目录（`AxonDocs/AxonDocs.exe`），Release 压缩整个目录。
- `axon-gui init` 取**与本包同版本 tag** 的模板，拿不到才退 `main`，避免 CLI 与模板错版本。

## [5.3.3] - 2026-11-23

### 新增

- 统一项目图标：母版 `assets/axon-mark.svg`（A + 中间那条通道），`tools/make_icons.py`
  一次生成 16–256 PNG、`axon.ico`、512 头像，并同步文档站 favicon、模板 logo、窗口图标。

## [5.3.2] - 2026-11-23

### 修复

- **`pip install` 之后 `axon-gui init` 生成的项目 `npm install` 必挂**（`TS2307`）：
  旧实现只有「在仓库里运行」才把 `core-js` 与 `core-py/axon` vendor 进新项目。现在两条
  路径统一，dist 缺了就退回 npm 取同版本预构建产物。
- 生成项目的 `[tool.uv.sources]` 键名仍写 `axon`，改成 `axon-gui`。

### 变更

- `core-js/dist` 进仓库；新增 `dist/build-info.json` 源码指纹，CI 只校验它（不同环境的
  `index.d.ts` 成员顺序不保证一致，不能按字节比对）。

## [5.3.1] - 2026-11-23

### 新增

- 文档站双形态：无 Python 后端时是纯说明书，在 `AxonGUI` 里打开时可点示例并看到
  每条消息的两端载荷。
- GitHub Pages 文档站、Release 多平台客户端（Windows / Linux）、Python 包与 npm 包。
- `axon-gui init` 脚手架、`tools/make_icons.py`。
