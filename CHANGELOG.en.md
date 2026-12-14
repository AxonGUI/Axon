## 6.0.8

### Breaking: host naming and layout unified

- **One host name everywhere**: `axon.hosts.qt` → `axon.hosts.pyside6` (`Pyside6Host`, `PYSIDE6_CAPS`), and `lib/hosts/qt.ts` → `lib/hosts/pyside6.ts` (`QWebChannelTransport` → `Pyside6Transport`). The three hosts are now named and shaped alike: `pyside6` / `pywebview` / `tauri`.
- **The Rust host is a library now**: `hosts/rust/tauri` is split into `src/lib.rs` (`axon_tauri_host::builder(controllers, web_root) -> tauri::Builder`) plus `src/main.rs` (the `axon-tauri-demo` binary), so templates can depend on it directly.
- **Cargo workspace at the repo root**: the host and the SDKs share one workspace; `sdk/rust/axon-controller` keeps its path.
- **caps corrected**: `pyside6` and `pywebview` now declare `codec` (the implementation existed; the declaration did not), and `codec` joins the caps vocabulary.

### Templates

- Template ids follow `<host>-<framework>`: `pyside6-vue`, `pywebview-vanilla`, `tauri-vue`, …
- `axon-gui init` accepts the old ids as aliases; the default template is `pyside6-vue`.


