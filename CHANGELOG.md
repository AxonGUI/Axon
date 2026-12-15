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


