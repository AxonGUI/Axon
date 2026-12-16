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


