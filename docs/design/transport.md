# 前端传输契约（IAxonTransport）

> 设计稿 v0.2 · 2026-12-10
> 本文定义 `core-js` 与宿主之间的唯一接口。前端代码（`Axon.*`）不依赖具体宿主；宿主差异全部被这个接口吸收。

## 1. 接口

```ts
export interface IAxonTransport {
  /** 建立通道；handshake 由宿主在前端 hello 之前提供。 */
  start(): void | Promise<void>;

  /** 控制器调用：obj 为 hello 中的控制器名，method 为方法名或属性名。 */
  call(req: { obj: string; method: string; args: unknown[]; sync: boolean }):
    unknown | Promise<unknown>;

  /** 宿主 → 前端：事件与状态。单信号复制一次，批量信号一次复制整个数组。 */
  onSignal(cb: (signals: unknown[]) => void): void;

  /** 前端 → 宿主：关闭窗口、结束会话。 */
  close(): void;
}
```

`start()` 的返回：QWebChannel 是同步的；pywebview/Tauri 是 Promise。`call` 的返回形状由宿主在 `start()` 时注入的 `supports_sync` 决定（见 §3）。

### 1.1 Step 0 的实现范围

第一版只落三项：`available()`（页面里有没有宿主传输对象）、`connect(target)`（把宿主对象写进 `AxonChannels`）、`disconnect()`。`call` / `onSignal` 要等第二个实现（pywebview）真正出现再收进接口——没有第二个实现之前先发明抽象，多半会在接入时推翻重写。

### 1.2 已落地形态（S4b，2026-12-10）

实际接口把「发」和「收」分开，比 §1 的 `call()` 更贴近现状（后端本来就是
「发出去、结果从信号回来」）：

```ts
send(payload: unknown): void;                       // 上行：一条调用 / 一批调用
onSignal(kind: SignalKind, cb: (data: any) => void): () => void;  // 下行订阅
type SignalKind = "reply" | "replyBatch" | "event" | "pycall";
```

为什么不是 `call(): unknown | Promise<unknown>`：QWebChannel 的 Slot 返回值是
布尔（「收到了吗」），不是调用结果；结果一直走 `returnReceiverSignal`。把
`call` 写成返回结果会逼着每个宿主再实现一遍请求-响应配对，而 `AxonCall`
已经有这张表了。`send` 的返回值因此是 `void`——pywebview 的 Promise 实现自己
吞掉，不许变成 unhandled rejection。

QWebChannel 的 `send` 直接调 `AxonJSCallHandler.onCall`，`onSignal("reply")`
连 `returnReceiverSignal`；形状与 S4b 之前完全一致，所以验证台读数不变
（74 / 74，新增 `transport/seam` 一条：调用必须经过传输层）。

### 1.3 pywebview 传输（S4c-1）

`PyWebviewTransport` 已落地，与 QWebChannel 的差别全部收敛在实现里：

- **合成 `AxonEnv`**：pywebview 没有 Qt 对象表，`web_name`/`caps`/`codec()`/`ready()`
  由前端补一个普通对象（`window.__axonWebName` / `window.__axonCaps` 由宿主注入）；
- **一条通道两个方向**：上行 `window.pywebview.api.axon_handle(json)`，下行
  `window.__axonSignal(kind, json)`（宿主 `evaluate_js` 推）；
- **编解码（6.0.12 起接通）**：宿主 `AxonBridge` 解入站参数、压出站结果，前端声明
  `supports_codec` / `supports_codec_ret` 均为 true；`AxonPYCall.returnReceiver` 走
  `api.axon_return`。

验证分两层：

- **假 api（不需要 GTK）**：验证台 `transport/pywebview_roundtrip` 用假 api 走完整往返
  （send → 假宿主回 `["c1","resolve",7]` → onSignal 收到），75 / 75；
- **真实 WebKitGTK（S4c-3）**：CI 作业 `pywebview`（`ubuntu-24.04` + `python3-gi` +
  `gir1.2-webkit2-4.1` + xvfb）跑 `tests/run_pywebview_smoke.py`：真窗口里
  `PyWebviewTransport` → `window.pywebview.api.axon_handle` → `AxonBridge` →
  `evaluate_js("__axonSignal('reply', …)")` → 前端回调，断言 `Echo.add(2,3)=5`
  与未知控制器 reject（含 `not found`）。读数 `PASS 2/2`（2026-12-10，run 48505485000 之后那次）。

Python 侧 `hosts/python/pywebview/__init__.py` 的 `AxonBridge` 分派逻辑由
`tests/run_pywebview_host_tests.py`（18 条、无 GTK）覆盖，CI 的 mypy 作业里跑。

**前端全链路（2026-12-10 已通）**：冒烟页面不再直接调 transport，而是走前端正常引导
`setTransport(new PyWebviewTransport())` → `AxonInit()` → `Axon.Ctl.add(2,3)` / 属性读 /
未知控制器 rejection。`Axon.Ctl` 代理不查 Qt 对象表（按 controller_id 发调用），所以
不需要控制器字典；`AxonInit` 需要的 `AxonPYCall`/`AxonJSCallHandler` 两个 Qt 对象由
transport 用空壳顶上（回包走 `onSignal("reply")`，`returnReceiver` 走 `api.axon_return`）。

**Windows 打包（2026-12-10 已通）**：CI 作业 `windows-pywebview` 用 PyInstaller
`--onefile` 打包冒烟（`--paths hosts/python`、`--add-data web`、hidden imports
`webview.platforms.edgechromium`/`winforms`），在 windows-latest 上跑真实 WebView2 窗口，
读数 `PASS 4/4`。

**6.0.15 状态（S4）**：上面「还没接的」均已接通——Python → JS 调用走 `axon_return`
回程；codec 开；多窗口与壳原语在 pywebview 上由 `AxonShell/tests/verify_pywebview.py`
（29 条，`hosts/python/pywebview` + `ShellWindow`）在真实窗口验证，CI 作业 `verify-pywebview` 跑。

## 2. 信号通道

宿主 → 前端的信号只有两种形态：

- **单信号**：`[item]`；
- **批量**：`[[item1, item2, …]]`（外层数组的零号元素是数组）。

规则：

- 前端必须两种都接受；宿主可以自由选择形态（批量是性能优化，不是语义）；
- 批量不得改变顺序语义；
- **调用返回值不得通过信号通道回传**。调用结果只走 `call` 的返回值（或 Promise）；跨控制器/跨源事件只走信号通道。

## 3. 同步语义

| 宿主 | `sync` | 应用可见形状 |
| --- | --- | --- |
| PySide6 / Qt C++ | ✅ | `Axon.Ctl.method(...)` 直接返回；`await` 也兼容 |
| pywebview | ❌ | 返回 Promise；必须 `await`（或 `.then`） |
| Tauri v2 | ❌ | 返回 Promise；必须 `await` |

规则：

- `sync=false` 时，属性级 `Axon.Ctl.prop` 返回 Promise；`Axon.Ctl.prop.get()` / `.set()` 同样返回 Promise；
- `sync=false` 时 `Axon.windows()` 等宿主级 API 也返回 Promise（或接受回调），由 caps 声明；
- 文档必须为每个宿主写一句「这里要 `await`」，并给出同一段代码在两态下的写法；
- 禁止用「伪同步」（轮询/`SharedArrayBuffer`/忙等）在 v1 里模拟同步；作为后续优化另行设计。

## 4. 引导与握手

1. 宿主创建窗口并加载前端；
2. 前端从 `Axon.caps` 读取宿主能力（由宿主在页面加载前注入）；
3. 前端发 hello（协议版本、控制器列表、caps 回执）；
4. 宿主回 hello 的确认（或错误），然后进入 `call`/信号通道。

协议版本与控制器握手细节见 `spec/controller.md`（sidecar 与前端共用同一套 hello 结构；宿主引导是外层）。

## 5. 三个实现

### 5.1 QWebChannel（PySide6 / Qt C++）

- `window.qt.webChannelTransport` + `qwebchannel.js`；同步对象桥是 Qt 独有贡献；
- 通道生命周期绑定窗口；崩溃后 webview 重建，通道随之重建；
- **唯一硬绑定**：`AxonChannel.ts` 的 QWebChannel import 与 `qwebchannel.js` 依赖。解绑后此处只剩 `QWebChannelTransport`。

### 5.2 pywebview

- `pywebview.api` 暴露一个方法 `axon_handle(json)`，请求/响应都是 JSON；前端把 Promise 映射到 `call`；
- `evaluate_js("window.__axonSignal(...)")` 推事件（注意 JSON.stringify 转义）；
- 媒体与静态资源走本地 HTTP server（需要 Range）；
- 无渲染进程崩溃事件；窗口关闭由 `window.events.closed` 提供。

### 5.3 Tauri v2

- `invoke("axon_call", { req })` 返回 Promise；事件用 `listen("axon://signal")`；
- 自定义 scheme 用 `register_uri_scheme_protocol`，Range 由处理器自行实现（参考 Qt 侧 `axon://` 语义）；
- 崩溃事件来自 webview 进程；主窗口与 sidecar 生命周期分开管理。

## 6. 错误与超时

- 调用失败：`AxonRemoteError`（`name` 为错误类别，`message` 首行 + `detail` traceback），跨传输保持一致；
- 超时：由前端的 `timeout` 选项驱动；宿主不得自行取消未超时的调用；
- 传输层错误（通道断开、窗口关闭）统一映射为 `AxonNotConnectedError` / `CHANNEL_LOST`，前端事件 `onError` 可见。

## 7. 测试钩子

- `__axonDebug.*` 只在测试宿主注册（`_debug_endpoints`），生产宿主编译期/运行期都不暴露；
- 跨宿主一致性测试使用同一个 `tests/web/tests.js` 与运行时 profile（见 `language-matrix.md` §6）。

## 8. 验收

1. 同一 `tests/web/tests.js` 在四个宿主上跑同一套断言（按 caps 过滤）；
2. `sync` 断言只在 qt/qt-cpp 上跑；其余宿主跑「Promise 形状」断言；
3. 三个传输实现各有一条「通道断开 → 未完成调用 reject」断言；
4. 前端源码中 QWebChannel 的 import 只出现在 `QWebChannelTransport` 一个文件。

## 9. pywebview 落地现状（2026-12-10）

- `PyWebviewTransport`（`core-js/lib/PyWebviewTransport.ts`）合成 `AxonEnv`（`supports_codec=false`、`supports_sync=false`），并在 `connect()` 里补 `AxonPYCall` / `AxonJSCallHandler` 两个 Qt 空壳——否则 `AxonInit` 会在缺通道时抛错；
- 下行（JS→Python）：`window.pywebview.api.axon_handle(json)`；上行（Python→JS）：`window.__axonInbound(json)`，回程走 `window.pywebview.api.axon_return({call_id, state, data})`，按 `call_id` 配对；
- 端到端验证：`hosts/python/tests/run_pywebview_smoke.py` 在真窗口里走 `AxonInit()` → `Axon.Ctl.add(2,3)` / 属性读 / 未知控制器 rejection，CI 作业 `pywebview`（ubuntu-24.04 + WebKitGTK + xvfb）`PASS 5/5`；
- Windows：同一脚本经 PyInstaller 打包后跑 `edgechromium`，CI 作业 `windows-pywebview` `PASS 5/5`（含 Python→JS 回程）；
- 尚未做：`codec` 开关、events/store 的跨窗口信号、多窗口、demo 应用打包；这些不影响「可换宿主」这条证明。
