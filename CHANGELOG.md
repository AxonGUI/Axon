## 6.0.8

### 破坏性变更：宿主命名与目录一次到位

- **宿主名统一**：`axon.hosts.qt` → `axon.hosts.pyside6`（`Pyside6Host`、`PYSIDE6_CAPS`），前端 `lib/hosts/qt.ts` → `lib/hosts/pyside6.ts`（`QWebChannelTransport` → `Pyside6Transport`）。三套宿主现在同名同构：`pyside6` / `pywebview` / `tauri`。
- **Rust 宿主变成库**：`hosts/rust/tauri` 拆成 `src/lib.rs`（`axon_tauri_host::builder(controllers, web_root) -> tauri::Builder`）+ `src/main.rs`（示例二进制 `axon-tauri-demo`），模板可以直接依赖它。
- **Rust 工作区上移**：`Cargo.toml` 工作区根移到仓库根，宿主与 SDK 同属一个 workspace；`sdk/rust/axon-controller` 路径不变。
- **caps 对齐**：`pyside6` 与 `pywebview` 都声明 `codec`（实现早就有，声明漏了）；caps 词表补 `codec`。

### 模板

- 模板 id 统一为 `<宿主>-<框架>`：`pyside6-vue` / `pyside6-react` / `pyside6-angular` / `pywebview-vanilla` / `pywebview-vue` / … / `tauri-vue` / `tauri-react` / `tauri-angular`。
- `axon-gui init` 支持旧 id（`vue`/`react`/`angular`/`pywebview`）作为别名；默认模板改为 `pyside6-vue`。


