# 宿主契约（AxonHost）

> 设计稿 v0.2 · 2026-12-10
> 本文定义「宿主」必须提供什么。每个宿主实现同一份契约；前端（`core-js`）不直接依赖宿主，只依赖 [transport.md](transport.md) 的 `IAxonTransport`。

## 1. 定义

**宿主**是一个进程，它拥有：窗口、webview、前端传输通道、自定义 scheme（含 Range）、窗口级事件（崩溃/关闭/加载失败）、以及**语义内核**（控制器注册表、Proxy、编解码、事件、多窗口绑定）。

宿主的主语言决定进程内控制器语言（见 [language-matrix.md](language-matrix.md)）。

## 2. 契约（形状）

Python 侧以 Protocol 表达；Rust/C++/Go 侧同构（trait / 抽象类 / 接口），方法名与语义一致：

```python
class AxonHost(Protocol):
    # 窗口
    def open_window(self, name: str, url: str, opts: WindowOpts) -> WindowHandle: ...
    def close_window(self, name: str) -> None: ...
    def windows(self) -> list[str]: ...
    def eval(self, name: str, js: str) -> Awaitable | None: ...   # 同步/异步由宿主决定

    # 传输
    def transport(self, name: str) -> TransportEndpoint: ...      # 绑到某个窗口

    # 资源与安全
    def register_scheme(self, scheme: str, handler: SchemeHandler) -> None: ...

    # 事件
    def on(self, event: str, cb: Callable) -> None: ...

    # 能力
    def caps(self) -> set[str]: ...

    # 内核
    def register_controller(self, ctrl) -> None: ...
    def serve(self) -> None: ...                                  # 跑事件循环
```

### 2.2 Step 1b 的落点

内核（注册表 + 分发）已从 Qt 里拆出来：`axon/AxonKernel.py` 不 import PySide6，宿主只需注入 `codec_probe` / `schedule_flush` / `send` 三个回调；`AxonJSCallHandler` 退成 QWebChannel 适配层。验收：无 PySide6 的 venv 里 `import axon.hosts.host`、`axon.AxonKernel` 并跑通一次分发（CI 的「内核不依赖 Qt」一步守着）。

### 2.2b Qt 专属能力的归位

`AxonMagicGUI` 靠 Qt 主线程的 `runSignal` 把 Python 可调用对象投递过去（`magicgui.py:5` import `QObject`/`Signal`/`Slot`，`run()` 走 `runSignal.emit`），没有 Qt 事件循环就无法工作，因此归 Qt 宿主：代码在 `hosts/python/axon/hosts/pyside6/magicgui.py`，公开入口是 `axon.hosts.pyside6.AxonMagicGUI`（7.0.0 起不再从 `axon` 顶层导出，旧入口删除）。

`AxonCall`（`hosts/python/axon/AxonPYCall.py`）现在是宿主无关的：窗口注册表在 `hosts/python/axon/AxonWindows.py`，JS 回包入口 `return_receiver` 不依赖 Qt，`qwebchannel` 的 `QObject`/`Signal` 外壳拆到 `hosts/python/axon/hosts/pyside6/AxonPYCallQt.py`（仅 Qt 宿主导入）。无 Qt 环境可导入 `axon` 的 `Axon` / `AxonEvent` / `AxonStore` / `AxonCross` / `AxonCall` / `AxonController` 与宿主无关内核。

### 2.1 Step 1a 的实现范围

第一版只落 `open_window` / `close_window` / `windows` / `eval` / `on` / `off` / `caps` / `register_controller`（`hosts/python/axon/hosts/host.py` 的 `AxonHost`，`hosts/python/axon/hosts/pyside6/__init__.py` 的 `Pyside6Host`）。`register_scheme` / `serve` 留到 pywebview 接入时再收：Qt 的 `axon://` 是进程级注册（`AxonEngineView` 导入即注册），没有可抽象的对象；事件循环由应用自己起，宿主不接管。

约束：

- 所有方法在「未知窗口/未知方案/未注册」时抛具名错误，不静默；
- `eval` 的同步/异步由 caps 的 `sync` 决定，签名不因宿主而变（见 transport.md §3）；
- `register_scheme` 在 macOS/WKWebView 上必须考虑「注册后不可重注册」的限制，宿主负责在首次 `open_window` 前完成；
- 宿主不得把自身特有的对象（`QWidget`、`QMenu`、`wry::WebView`）暴露给应用层；应用层只看到窗口句柄与事件。

## 3. 窗口原语

| 原语 | 语义 | 必需 |
| --- | --- | --- |
| `open_window(name, url, opts)` | 创建窗口并加载 `url`；`opts` 含 title/size/frameless/transparent/tray | ✅ |
| `close_window(name)` / `windows()` | 关闭、枚举 | ✅ |
| `set_title` / `set_size` / `set_position` / `show` / `hide` | 窗口属性 | ✅（不支持的具体项显式报错） |
| `reload(name)` | 重新加载**当前** URL | ✅ |
| `load(name, url)` | 改 URL 并重新加载，成功才更新 | ✅ |
| `show_devtools(name)` | 调试（测试宿主可注册受保护钩子） | 可选 |

### 3.1 窗口行为的事件化

窗口操作必须产生应用层事件（`on("window_closed")`、`on("window_opened")` 等），保证「观察者」与「执行者」共用一套窗口身份。禁止出现「通过系统按钮关窗」与「由宿主关窗」两条不等价路径（5.8.14 修复的 `bgWindow` 漂移即此类）。

### 3.2 事件幂等

`close_window` / `host.close()` 在已关闭状态下必须无副作用地成功（幂等）。同一事件不得因重入产生两次回调；同窗口重复注册同一 `controller+event+id` 必须在注册表层去重。

## 4. 资源与安全

### 4.1 自定义 scheme（`axon://`）

- 只服务注册表中存在的目录；越界（`../`、编码绕过、绝对路径）一律 fail；
- **支持 Range**：`206`、`Content-Range`、`Accept-Ranges`；非法 Range → `416`；空文件 → `200`；后缀 `bytes=-N` 正确；
- 仅 GET/HEAD；其他方法 `405`；
- 内容类型按扩展名映射，未知扩展名走 octet-stream（避免浏览器嗅探执行）。

### 4.2 受限目录先于窗口创建

Linux/macOS/Windows 都必须在 `open_window` 前完成目录授权（否则第一帧的 `img/video` 请求被拒，表现为「图片闪一下就没了」）。宿主负责把这一步从「用户记得写」变成「宿主保证」。

### 4.3 导航与权限

- 外链默认走系统浏览器（或注册表声明的处理方式），不允许 webview 内导航接管；
- 新窗口请求默认拒绝，除非注册表声明；
- 前端可用的浏览器权限（剪贴板、通知、摄像头）由 caps 声明，宿主实现对应授权。

## 5. 生命周期与失联

### 5.1 状态机

```
created → loading → loaded → (通信中) → closed
                ↘ load_failed（可重试）
loaded → crashed（渲染进程崩溃）→ 可重建
```

- `loaded` 只在加载成功后置位（5.8.6 修复的 `loadFinished(bool)` 未接住的问题，所有宿主都必须遵守）；
- `crashed` 必须带上下文：`webName`、`url`、退出码/原因、是否可恢复；
- 注入的测试钩子（`crashed`、`windowClosed`）只在测试宿主注册，且必须在文档里标注。

### 5.2 失联语义

- 宿主进程退出 → 未完成的调用全部以 `AxonNotConnectedError` reject；
- 窗口关闭 → 发 `windowClosed`，之后对该窗口的调用按「不区分窗口」的 `AxonNotConnectedError` 处理；
- 重连：窗口重载后由前端重新 hello，宿主不得依赖旧注册表；事件订阅在重载后失效，需重新订阅（文档已声明）；
- 重启窗口（重建 webview）必须重新注册 scheme 与受限目录（宿主负责）。

### 5.3 窗口就绪（`AxonInit`）语义（6.0.18）

「窗口存在」与「页面里的 Axon 通道就绪」是两件事：窗口一创建就进窗口表（`windows()` 可见），
但只有页面完成 `AxonInit()` 并向宿主发 `AxonEnv.ready` 之后，跨窗口调用才能落到它上面。
各宿主（PySide6 / pywebview / Tauri 2 / MyGo）统一如下，且文案一致：

| 情况 | 行为 | 错误 / 结果 |
| --- | --- | --- |
| 目标窗口不在表里（没创建或已关闭）| 立即失败 | `AxonNotConnectedError`，文案 ``web `x` not found``（宿主侧：`窗口 x 不存在`）|
| 目标窗口在表里但页面还没完成 `AxonInit()` | 立即失败，**不**等 `timeout` | `AxonWindowNotReadyError`（`code=WINDOW_NOT_READY`，继承 `AxonNotConnectedError`），文案 ``窗口 `x` 还没有就绪（页面还没有完成 AxonInit）`` |
| 广播 `broadcast` | 不等未就绪窗口，其余窗口照常返回 | 未就绪窗口逐窗口给出 `{web, ok: false, error: "AxonWindowNotReadyError: …"}` |
| 事件广播 `emit` / `emit_to` | `emit` 跳过未就绪窗口，不计数；`emit_to` 立即失败 | 同上的 `AxonWindowNotReadyError` |
| 页面开始加载 / 重载 / 崩溃 | 该窗口回到未就绪，直到再次 `ready` | 次调用按「未就绪」处理 |

就绪标记由各行宿主维护：Qt / pywebview 看 `AxonGUI._js_ready`（`AxonEnv.ready` 置位、`loadStarted` 与崩溃清零）；
Tauri 宿主在 `Cross` 里按窗口 label 记录（`dispatch_store` 收到 `AxonEnv.ready` 置位，`on_page_load(Started)`
与窗口注销清零）；MyGo 宿主在 `Host` 里按窗口 label 记录（`AxonEnv.ready` 置位，开始加载/加载失败/关闭清零）。JS 里看到的是 `AxonRemoteError`，`message` 以 `AxonWindowNotReadyError: 窗口 …` 开头。

## 6. 崩溃与诊断

| 事件 | 载荷 | 语义 |
| --- | --- | --- |
| `render_process_terminated` | `webName`、`url`、`exitCode`、`reason`、`recoverable` | 渲染进程崩溃；可重建 |
| `load_failed` | `webName`、`url`、错误摘要 | 加载失败；不置 `loaded` |
| `window_closed` | `webName` | 窗口关闭；与崩溃区分 |

Qt 宿主用 `renderProcessTerminated`，Tauri 用 webview 进程事件；pywebview、Tauri 与 MyGo 都不声明 `renderCrash`（没有该事件），文档显式声明。

## 7. caps

宿主在引导阶段声明能力集；前端据此判断窗口与资源能力，不支持就降级。语义层（调用/属性/事件/编解码/多控制器/远程控制器/Store）在所有宿主上一致，**不进 caps**。

词表固定，单一真相源是 `hosts/python/tests/run_host_caps_tests.py` 的 `VOCAB`（11 个）；新增 cap 必须同时改词表、本表与文档矩阵 `AxonDocs/web/guide/hosts.md`（中英）。

| cap | 含义 | Qt（`Pyside6Host`）| pywebview（`PyWebviewHost`）| Tauri 2（`hosts/rust/tauri`）| MyGo（`hosts/go/mygo`）|
| --- | --- | --- | --- | --- | --- |
| `window.multi` | 多窗口（JS 可自行开窗）| ✅ | ✅ | ❌（窗口只能由宿主创建）| ❌（窗口只能由宿主创建）|
| `window.frameless` | 无边框（Qt 用 `AxonGUIOptions.frameless`；pywebview 用 `frameless + easy_drag`）| ✅ | ✅ | ❌ | ❌ |
| `window.drag` | 自绘标题栏的拖动区（`set_drag_regions`）| ✅ | ❌ | ❌ | ❌ |
| `window.menu` | 原生菜单（`popup_menu` / `close_menu` / `system_menu`）| ✅ | ❌ | ❌ | ❌ |
| `tray` | 系统托盘（真实创建成功才声明）| ❌ | ❌ | ⚠ 条件声明 | ❌ |
| `window.control` | 窗口控制与状态（`window_control` / `window_state`；Qt 27 种操作、pywebview 24 种、Tauri/MyGo 各 9 种）| ✅ | ✅ | ✅ | ✅ |
| `window.screens` | 屏幕信息（Qt 含工作区）| ✅ | ✅ | ✅（有显示器时）| ✅（有显示器时）|
| `scheme.range` | `axon://` 支持 Range | ✅ | ❌ | ✅ | ✅ |
| `renderCrash` | 渲染进程崩溃事件 | ✅ | ❌ | ❌ | ❌ |
| `asset` | 资产文件接口 | ✅ | ✅ | ✅ | ✅ |
| `codec` | 编解码（gzip，≥256KB）| ✅ | ✅ | ✅（压缩通道可用时）| ✅（压缩通道可用时，默认开）|

未实现的能力**不写进 caps**：`devtools` 在所有宿主里都没有实现，不出现在任何 caps 中；托盘只有 Tauri 宿主实现，且只在 `TrayIconBuilder::build` 成功后才声明 `tray`（Qt/pywebview/MyGo 不声明）。`window.drag` 与 Qt 的 `window.frameless` 在 6.0.12 按 §10 的前提重新加回（消费方 AxonShell 0.5，断言语义见 §10）。Tauri 早期多声明了一个 `window.state`（与 `window.control` 重叠、无消费方、不在词表），6.0.14 起删除——窗口控制与状态统一由 `window.control` 覆盖。

`window_state(name)` 的字段在所有宿主一致（见 `ui-thread-and-shell.md`）：`visible` / `minimized` / `maximized` / `fullscreen` / `focused` / `alwaysOnTop` / `resizable` / `x` / `y` / `width` / `height`；后端观测不到的字段为 `None`（不拿 `False` 冒充「没有最小化」），未知窗口抛 `AxonNotConnectedError`（Tauri 侧是同样语义的错误串）。Qt 全可读；pywebview 的 `focused` 恒为 `None`（后端没有焦点读回），`visible` / `minimized` / `maximized` / `fullscreen` 由 GTK 状态读回（其他后端用事件 + 控制操作跟踪），`alwaysOnTop` / `resizable` / 几何读窗口属性。MyGo 的 11 个字段与几何都可读（来自 MyGo 窗口）。`screens()` 的字段：`x` / `y` / `width` / `height` / `scale` / `primary`，Qt 另给工作区四字段（`workX` / `workY` / `workWidth` / `workHeight`）。

壳事件（宿主 `on(event, cb)`；前端对应的控制器事件见 `ui-thread-and-shell.md`）：

| 事件 | 载荷 | 语义 |
| --- | --- | --- |
| `windowState` | 宿主窗口状态（同 `window_state` 字段） | 位置/尺寸/最大化/全屏/焦点变化，60ms 合并后推一次 |
| `windowCloseRequested` | `{webName}` | 关闭守卫拦截了这次关闭，等页面 `confirmClose()` |
| `windowMenu` | `{webName, requestId, id}` | 原生菜单选中项；`id` 为 `null` 表示取消 |
| `windowClosed` | `{webName}` | 窗口确实已关闭 |

规则：

- caps 是**声明**，不是承诺：声明了就必须实现；没声明则前端降级；
- caps 差异必须出现在验收报告的「不适用清单」里，禁止静默跳过；
- 新增 cap 是规范变更，必须同时更新本表、一致性套件与文档。

## 8. 验收

1. 同一份前端代码在所有宿主上跑通同一个应用，**前端零改动**；
2. 只有 caps 差异被观察（如 `tray` 的缺失、`renderCrash` 记「不适用」），且每项都有显式断言或「不适用」记录；
3. 崩溃、加载失败、关闭、重连四条路径在每个宿主上各有一条断言（pywebview 的 `renderCrash` 记「不适用」）；
4. 稳定导航（`axon://` Range）在每个宿主上各有一组断言（含 206/416/HEAD/gzip）；
5. bring-up 模式（宿主 + 临时 Python 内核）不得出现在发布物中，完成即删。

## 9. 开放问题

- `eval` 的返回形状：Qt 走 QWebChannel 可同步，Rust/C++ 宿主是否统一为「异步返回 Promise」以避免双形态？
- 多窗口下「宿主级崩溃」与「单窗口崩溃」的边界（当前假设单窗口崩溃不拖垮宿主）；
- 受限目录的声明时机：`open_window` 参数 vs 注册表全局，二选一（当前倾向注册表全局 + 宿主保证）。

## 10. 扩展能力路线（已裁剪，等消费方）

5.8.17 从 caps 里删掉了 `window.tray`（后由 Tauri 以 `tray` 名重新实现）、`devtools`、`window.drag`，宿主契约里的
`set_drag_regions` 一并删除。它们不是「永远不做」，而是**没有真实实现、也没有消费方**；
等有应用真的需要时，按下面的方式作为可选配套加回，而不是先声明一个空能力。

**6.0.12 已按本规则加回 Qt 的 `window.frameless` / `window.drag` / `window.menu`**：
消费方是 AxonShell 0.5（`ShellWindow` 的壳原语），断言是 `run_multi_window_tests.py`
的 `host/frameless-window`、`shell/drag-regions`、`shell/menu-event`、`shell/close-guard`、
`shell/close-confirm` 与宿主 caps 契约 `run_host_caps_tests.py`；托盘 token 是 `tray`（Tauri 宿主已实现并条件声明，Qt/pywebview 仍保持未实现、不声明），`devtools` 在所有宿主都未实现、不声明。

加回的统一前提（三项缺一不可）：

1. **真实消费方**：至少一个仓库（templates / AxonShell / 应用仓）真的用它，且能写出验收；
2. **ADR**：写清语义、平台差异与降级方式（caps 是声明，声明了就必须实现）；
3. **断言**：一致性套件里每个宿主一条正例 + 一条「不支持」的反例，差异进「不适用清单」。

| 能力 | 目标语义 | Qt 侧做法 | pywebview 侧做法 | 进入条件 |
| --- | --- | --- | --- | --- |
| `tray` | 托盘图标 + 菜单 + 点击行为 | `QSystemTrayIcon` + `QMenu`；事件走现有宿主信号 | pywebview 无托盘 API；Windows 可用 `pystray` 旁路，Linux/macOS 记不适用 | 已由 Tauri 宿主实现（`TrayIconBuilder`，创建成功才声明）；Qt/pywebview 等常驻托盘消费方再按三前提加回 |
| `devtools` | 打开/关闭开发者工具 | `QWebEnginePage` 的 inspector（需在创建页面前启用 DevTools 属性） | pywebview `debug=True` 启动时自带；运行期打开需按后端实现 | 出现调试/诊断类消费方；注意 devtools 与本机安全边界（默认仅开发模式） |
| `window.drag` / `set_drag_regions` | 在指定矩形区域拖动窗口（自绘标题栏） | ✅ 6.0.12（`WM_NCHITTEST` → `HTCAPTION`） | ❌ | 已满足（Qt）；pywebview 不声明（6.0.15 壳用 `enableFallback` 手动拖窗）；Tauri 待 S5 |
| Qt `window.frameless` | 创建无边框窗口 | ✅ 6.0.12（`AxonGUIOptions.frameless` → `Qt.FramelessWindowHint`）| 已有（`frameless + easy_drag`） | 已满足 |
| `window.menu` / `popup_menu` | 原生右键/系统菜单 | ✅ 6.0.12（`QMenu`） | ❌ | 已满足（Qt）；pywebview 不声明（6.0.15）；Tauri 待 S5 |

**6.0.15（S4）**：pywebview 宿主补齐壳原语——`window_control` 从 5 种操作扩到 24 种（`flash` / `skip_taskbar` / `set_max_size` 仍不支持，抛 `AxonCapabilityError`；`begin_system_move` / `system_menu` 返回 `False` 让壳走 JS 兜底）、`window_state` 11 字段同形（`focused` 恒 `None`）、`windowState` / `windowCloseRequested` / `windowClosed` 宿主事件；`window.drag` / `window.menu` / `tray` 不声明。验收：`AxonShell/tests/verify_pywebview.py` 29 条。

设计取向：

- 托盘与 devtools 是**宿主能力**，前端只读 caps 决定是否显示入口，不直接调后端 API；
- 区域拖拽依赖「无边框窗口」这个前置；Qt 侧不先做 `frameless` 就没有 `window.drag` 的意义；
- 这些能力都不进核心语义层——语义层（调用/属性/事件/编解码/多控制器）在所有宿主上必须完全一致。

## 11. Rust 宿主运行时服务（6.0.16）

Tauri 宿主除了内核语义（`axon-controller`）之外，还向 Rust 控制器暴露一组宿主服务（`axon_tauri_host`）。
此前「宿主 → JS 事件 / Store / 跨窗口 / 开窗」在 Rust 侧没有公开 API（文档写的是「宿主侧没有的部分」），
6.0.16 起补齐——消费方是 AxonDocs 的 Rust 客户端（`DemoController` 的 35 张示例卡逐张验收）。

| 模块 | API | 语义（对齐 Python 宿主） |
| --- | --- | --- |
| `runtime` | `windows()` / `has_window(label)` | 当前窗口名列表（排序）/ 窗口是否存在 |
| `runtime` | `open_window(label, page, title, width, height)` / `close_window(label)` | 新建窗口加载应用内页面（相对 `frontendDist`）/ 关闭窗口（不存在返回 `Ok(false)`）；窗口操作切回主线程执行 |
| `runtime` | `call_js(web, controller, func, args, timeout_ms)` / `call_js_with_kwargs` / `get_js` / `set_js` | 调/读写指定窗口里的 JS 控制器（`type: call / get / set`），阻塞到回包或超时 |
| `runtime` | `broadcast_js(controller, func, args, kwargs, exclude, timeout_ms)` | 广播给所有窗口（可排除），返回 `[{web, ok, value|error}]` |
| `runtime` | `emit(event, args, exclude)` / `emit_to(web, event, args, timeout_ms)` | 向网页推 `AxonEvent`（`dispatchEvent`） |
| `runtime` | `run_on_main_thread(f)` / `is_main_thread()` / `main_label()` | 回 UI 主线程执行（已在主线程就地执行） |
| `store` | `create` / `remove_web` / `read` / `write` | 与 JS `AxonStore` 共用同一张表：`createStore` 登记窗口，`set` 写表并推 `setFromPeer` 给持有窗口（不循环） |
| `events` | `on(event, listener)` | 接收 JS `AxonEvent.dispatchPYEvent` 发来的事件（监听器在请求线程里被调用） |
| `assets` | `from_bytes` / `from_file` / `release` / `count` | 资产登记；Windows 上 URL 前缀是 `http://axon.localhost/asset/…`（WebView2 把自定义 scheme 映射为 `http://<scheme>.localhost`），其余平台是 `axon://asset/…`；解析 token 时也认 wry 还原后的 `axon://localhost/asset/…`（Windows 上协议处理函数收到的就是这一形态） |

宿主约定：

- **主窗口名**：`AXON_MAIN_LABEL` 指定（默认取 `tauri.conf.json` 的 `main` 窗口；没有 `main` 时取第一个非 `second` / `bad` 的窗口）。`js::install` 只装在主窗口上，`web_name` 取窗口 label；窗口 label 不是 `main` 的应用（如 AxonDocs 的 `AxonDocs`）用 `AXON_MAIN_LABEL` 或让 Tauri 自动识别。
- **运行时新建的窗口**（`runtime::open_window`）在 `on_page_load` 里自动登记进跨窗口表并注入 `window.__axonHostEnv`，不需要宿主额外接线。
- **应用级验收脚本**：`AXON_VERIFY=1` + `AXON_VERIFY_JS=<文件>` 在页面加载后先注入该 JS（由它定义 `window.__axonVerify()`），再由宿主轮询并 `axon_verify_done` 退出；`AXON_VERIFY` 不设时零开销。同一文档只启动一个轮询循环（`window.__AXON_VERIFY_STARTED` 守卫），`setup` 对已在目标 URL 上的窗口不再 `navigate`——WebView2 对同 URL 导航也会再触发一次 `on_page_load(Finished)`，否则脚本被注入两遍、两个循环并发调用 `__axonVerify`（6.0.17 修）。
- **Python 与 Rust 的行为边界**：`Axon.window()` 的窗口控制操作（最小化/最大化/置顶等）仍走网页侧 `window_control` 命令；Rust 侧只提供 `open_window` / `close_window` / `windows` / `has_window`。


## 12. Go / MyGo 宿主（6.0.19）

`hosts/go/mygo` 是第五个宿主，也是 Go 语言的进程内内核实现：
`sdk/go` 新增 `Host`（注册表 + 反射控制器 + 编解码 + JS 桥 + sidecar 管理），
`hosts/go/mygo` 负责 MyGo 窗口、协议、就绪注入、跨窗口、Store、事件、资产与验证台。

| 文件 | 内容 |
| --- | --- |
| `sdk/go/host.go` | `Host` 内核：`Register` / `DispatchLine`、JS 桥、sidecar（`NewHost` / `NewHostWithCodec`）|
| `sdk/go/codec.go` | 大字符串 gzip + `__axon_gz` 转义（与 Python/Rust 同规则）|
| `sdk/go/js.go` / `remote.go` | 宿主调 JS（`JSCall/JSGet/JSSet`）与进程外控制器（stdio）|
| `hosts/go/mygo/host.go` | MyGo 宿主：窗口表、就绪状态、`AxonHost` / `AxonEvent` 控制器、跨窗口、Store、窗口控制/状态、验证台命令 |
| `hosts/go/mygo/assets.go` | 内存/磁盘资产、`axon://asset` URL、Range（206/416/后缀）、CORS |
| `hosts/go/mygo/cmd/axon-mygo` | 示例（`Greeter`）与 `AXON_TEST_CONTROLLER=1` 时的验证控制器（`AxonEvent` / `PYAxonStoreSyncManager` / 资产等）|

契约与其余宿主一致（§5.3 立即失败、§7 caps、`window_control` 9 种操作、11 字段 `window_state`、`loadFailed`、`last_load`、`AxonCross`、`AxonEvent`、`AxonStore`、`asset` + Range、`codec`）。
前端传输是 `core-js/lib/hosts/mygo.ts`（`MyGoTransport`）：`window.mygo.call("Axon.Handle", rawJSON)` 上行，
`window.__axonSignal` / `window.__axonInbound` 下行；页面加载后宿主注入 `window.__axonHostEnv`（`host: "mygo"`）。

验证：`hosts/go/mygo/host_test.go`（无 GUI 单测）+ 真窗口冒烟（`AXON_MYGO_SECOND=1`）+ 验证台
`index_mygo.html`（`AXON_VERIFY=1`，53 条零跳过）+ CI 的 Linux/Windows/macOS 三平台作业。
MyGo 不在 `run_host_caps_tests.py`（只覆盖 Python 宿主）里，caps 由验证台的
`__axonExpectedCaps`（`need` / `forbid`）守；`AXON_VERIFY_JS` 可换验收脚本，WebView2 上同时验证
单个文档只启动一个验证循环（`window.__AXON_VERIFY_STARTED`）。宿主是 Go 实现，Go 模块要求 Go 1.27+
（MyGo 的约束）；不随 `axon-gui` wheel 发布，从仓库构建。
