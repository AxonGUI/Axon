## 6.0.11

### Fixed

- Under `AXON_VERIFY=1` the Tauri host now also injects `window.__AXON_VERIFY = true` (in setup and again after page load). Pages use it to trigger the open-window check without relying on the bundler's `import.meta.env` (Angular does not replace it).
- The `tauri-angular` template's `frontendDist` now points at `../web/dist/browser` (Angular's output layout); `../web/dist` 404s.

### Verification

- Locally (xvfb + WebKitGTK): `tauri-vue` → `VERIFY PASS add=true`; `tauri-angular` follows the same path with `dist/browser` + the host flag.

## 6.0.10

### Fixed

- **Tauri host loading Vite apps**: windows now navigate to Tauri's own asset protocol `tauri://localhost/index.html` (same origin as IPC, so ES modules load). With the `axon://` URL from config, WebKitGTK did not load module scripts — blank page, and `__axonHostEnv` never arrived.
- **Injection moved to page load**: `__axonHostEnv` and the `AXON_VERIFY` hook are injected in `on_page_load(Finished)` instead of `setup` (an eval against a window that then navigates is discarded).
- The custom `axon` protocol stays as a fallback (still sends CORS headers).

### Verification

- `tauri-vue` template locally (xvfb + WebKitGTK) with `AXON_VERIFY=1` → `VERIFY PASS add=true`.
- Other readings unchanged: web 76/76, pywebview 74/0/0, multi 32/0, resilience 20/0, media 11/0.

## 6.0.9

### Fixed

- **PyWebviewHost assets and controllers**: `open_window` now runs `AxonKernel.auto_register` and merges `controllerDict` (class-registered controllers such as `PYAxonStoreSyncManager` were missing in the pywebview host before); dispatch falls back to the kernel registry.
- **Portable assets**: `AxonAsset` gained a URL factory and `read(token)`; PyWebviewHost serves `/__axon_asset/<token>/<name>` from a loopback HTTP server on an ephemeral port; both `pyside6` and `pywebview` declare `asset` in caps. Asset assertions in the verifier gate on `caps.asset` — Linux and macOS WKWebView both 74/0/0.
- **Open-window verification hook**: the Tauri host calls `window.__axonVerify()` under `AXON_VERIFY=1` and turns the result into `VERIFY PASS/FAIL` plus an exit code (used by template CI).

### Verification

- Frontend verifier: pyside6 **76/76**, pywebview **74/0/0** (Linux and macOS), multi-window 39/0, resilience 20/0, media 11/0.
- PyWebview host smoke 15/15; caps contract green for `pyside6` (11) and `pywebview` (9); Tauri invoke smoke 12/12.

## 6.0.8

### Breaking: host naming and layout unified

- **One host name everywhere**: `axon.hosts.qt` → `axon.hosts.pyside6` (`Pyside6Host`, `PYSIDE6_CAPS`), and `lib/hosts/qt.ts` → `lib/hosts/pyside6.ts` (`QWebChannelTransport` → `Pyside6Transport`). The three hosts are now named and shaped alike: `pyside6` / `pywebview` / `tauri`.
- **The Rust host is a library now**: `hosts/rust/tauri` is split into `src/lib.rs` (`axon_tauri_host::builder(controllers, web_root) -> tauri::Builder`) plus `src/main.rs` (the `axon-tauri-demo` binary), so templates can depend on it directly.
- **Cargo workspace at the repo root**: the host and the SDKs share one workspace; `sdk/rust/axon-controller` keeps its path.
- **caps corrected**: `pyside6` and `pywebview` now declare `codec` (the implementation existed; the declaration did not), and `codec` joins the caps vocabulary.

### Templates

- Template ids follow `<host>-<framework>`: `pyside6-vue`, `pywebview-vanilla`, `tauri-vue`, …
- `axon-gui init` accepts the old ids as aliases; the default template is `pyside6-vue`.


