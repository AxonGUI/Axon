## 7.3.0

### Changed: MCP adapter folded into the main package via `pip install "axon-gui[mcp]"`

- **Built-in `axon.mcp`**: the MCP protocol, transports, auth and audit code moved from the separate `axon-gui-mcp` distribution into `axon.mcp`; install `pip install "axon-gui[mcp]"` to use it (stdlib only, no third-party MCP SDK dependency).
- **Entry points**: new `axon-gui mcp --app myapp:Files --transport stdio`; the `axon-gui-mcp` script stays available; HTTP tokens default to `$XDG_CONFIG_HOME/axon-gui-mcp/token` (0600).
- **Removed**: the separate `axon-gui-mcp` distribution and `mcp/` directory are gone; a default `axon-gui` install still has no Qt/pywebview host dependency.

### Verification

- Local (Linux, Python 3.12): `hosts/python/tests/test_tools.py` 10/10, `hosts/python/tests/test_mcp.py` 11/11; `mypy --strict` (including `axon.mcp`) and `pyright` 0 errors; `axon-gui mcp` stdio smoke passed; existing tests all passed.

## 7.2.0

### Added: controller tool projection and an optional MCP adapter package

- **`@tool` + `ToolRegistry`** (`axon.tools`, zero dependencies): decorate controller methods with `@tool` to expose them as tools — id, input JSON Schema, description and MCP annotations derive from the signature/type hints; groups, argument validation, sync/async calls, timeouts, cancellation, progress via `ToolCallContext`, output truncation and `ToolResult.structured`.
- **Optional MCP package `axon-gui-mcp`** (`mcp/`, separate distribution): `tools/list` / `tools/call`, `initialize`, cancellation and progress notifications, `notifications/tools/list_changed`, JSONL audit; stdio and local HTTP (mandatory Bearer token, 127.0.0.1 by default); `dangerous=True` tools are denied by default unless `--dangerous-policy allow`.
- **CLI**: `axon-gui-mcp --app myapp:Files --transport stdio` (`--app` accepts a controller instance, class, list, factory, or `ToolRegistry`); HTTP tokens default to `$XDG_CONFIG_HOME/axon-gui-mcp/token` (0600) and are never printed.
- **Boundaries**: core `axon` has no MCP dependency; the MCP package has no PySide6 dependency; the distribution is named `axon-gui-mcp` because `axon-mcp` is taken on PyPI by an unrelated project.

### Verification

- Local (Linux, Python 3.12): `hosts/python/tests/test_tools.py` 10/10, `mcp/tests/test_mcp.py` 11/11; `mypy --strict` (`axon.tools` and `mcp/axon_gui_mcp`), `pyright` 0 errors; CLI stdio smoke passed; existing `tests/test_*.py` all passed.

## 7.1.1

### Fixed: regeneration loop in the default Vite plugin and `axon-gui types`

- **Vite plugin ignores its own output**: when watching file changes, `axon-gui/vite-plugin` skips the generator's outputs (`axon.generated.ts`, `js_controllers.py`, `axon_generated.rs`, `axon_generated.go`) so it cannot trigger another generation round.
- **CLI does not rewrite unchanged files**: in non-`--check` mode `axon-gui types` compares against the existing file and leaves it untouched when unchanged, so mtime changes no longer retrigger dev servers.

### Verification

- `python3 hosts/python/tests/test_typecodegen.py` and `test_typecodegen_langs.py` pass; after the fix, launching Vite in the pywebview-vanilla template with deleted outputs wrote them exactly once (30 writes in 8 seconds before the fix).

## 7.1.0

### New: `axon-gui types` covers Rust / Go controllers and emits typed clients for front-end controllers

- **Four directions**: Python controllers (`@AxonController`), Rust controllers (`#[axon_controller::controller]` / `#[axon::controller]`) and Go controllers (structs registered with `axonmygo.New`) merge into `web/src/axon.generated.ts`; controllers registered with `AxonController.register` in the front end also generate typed clients for the project host: Python (`controller/js_controllers.py`), Rust (`src-tauri/src/axon_generated.rs`) or Go (`host/axon_generated.go`).
- **Auto-detection and CLI**: `axon-gui types` without arguments detects the project layout (`controller/` / `src-tauri/src` / `host/` / `web/src`); `--only auto|ts|py|rust|go|both|all` selects directions; new `--rust-source` / `--go-source` / `--rust-out` / `--go-out` / `--go-package`; `--js` is optional.
- **Output paths**: Rust defaults to `src-tauri/src/axon_generated.rs` (`mod axon_generated;` in `main.rs`); Go defaults to `host/axon_generated.go` (`package main`, using `JSCall/JSGet/JSSet` from `sdk/go`).
- **Templates**: all 13 templates ship `npm run types` / `npm run types:check`, drop the stale `web/src/axon.d.ts`; Tauri templates read Rust controllers, MyGo templates read Go controllers, and CI runs `types:check`.
- **Docs**: the Chinese and English "type generation" pages in `AxonDocs` now document all four directions and per-host tabs.

### Verification

- Local (Linux, Python 3.12, Go 1.27.5): `unittest` 24/24 (including `test_typecodegen.py` and `test_typecodegen_langs.py`); `mypy --strict` (38 files), `tools/typecheck_hosts.py` and `pyright` report 0 errors; `npx tsc --noEmit` and `npm run build` pass (dist stamp 3.1.0); generated empty and populated clients in temporary Tauri / MyGo templates pass `cargo check --offline` and `go build`.

## 7.0.0

### Breaking change: the Python distribution root moves to `hosts/python`, Qt entry points move to `axon.hosts.pyside6`

- **Layout**: the Python runtime distribution moves from `core-py/` to `hosts/python/` (`pyproject.toml`, `uv.lock`, `axon/`, `tests/`, `benchmarks/`, `README.md`). The PyPI package name and the `axon` import path are unchanged; `pip install "axon-gui[qt]"` / `[webview]` still work.
- **Qt-only entry points**: `AxonGUI`, `AxonGUIOptions` and `AxonMagicGUI` are no longer exported from top-level `axon`, and no compatibility shim remains; `axon.AxonGUI` / `axon.AxonMagicGUI` raise an `AttributeError` naming the replacement. Use `from axon.hosts.pyside6 import AxonGUI, AxonGUIOptions, AxonMagicGUI`. `AxonMagicGUI` ships inside the PySide6 host package rather than a separate repository.
- **Qt implementations moved**: `AxonEngineView`, `AxonEnv`, `AxonPYCallQt`, `AxonJSCallHandler` and `magicgui.py` now live only under `hosts/python/axon/hosts/pyside6/`; the cross-window handler `AxonCrossCallHandler` moved down to the host-neutral `hosts/python/axon/AxonCrossHandler.py`.
- **Frontend / JS API**: the `axon-gui` npm package version is aligned with the Python major as `3.0.0`; there are no breaking JS API changes, and the Python and npm packages continue to release together.
- **Tooling and CI**: workflows, release scripts, typecheck, docs and `axon-gui init` vendoring all use the new paths; generated projects still vendor the runtime from `hosts/python/axon`.

### Verification

- Local (Linux, Python 3.12, PySide6 6.11.1, xvfb): `unittest` 16/16; `tests/run_web_tests.py` 76/76; `run_multi_window_tests.py` 42/42; `run_resilience_tests.py` 20/20; `run_media_tests.py` 11/11; `run_window_visibility_test.py` 6/6; `run_pywebview_host_tests.py` 18/18; pywebview smoke 15/15; `run_host_caps_tests.py` 4/4; `mypy --strict` (33 files), `tools/typecheck_hosts.py`, `pyright` (0 errors) and `npx tsc --noEmit` pass; the 7.0.0 wheel built by `uv build` imports `axon` and `axon.hosts.pywebview` without PySide6 and rejects the top-level `AxonGUI` import; `npm run build` emits dist stamped 3.0.0.

## 6.0.20

### Changed: Qt is no longer a default dependency; install the extra for your host

- **Dependency split**: `axon-gui` now has an empty `dependencies` list — `pip install axon-gui` no longer pulls `PySide6`. Use `pip install "axon-gui[qt]"` for the Qt host (`PySide6>=6.7,<7.0`) and `pip install "axon-gui[webview]"` for the pywebview host (`pywebview>=6.2`). The CLI, Python kernel and `axon.hosts.pywebview` import and run without Qt installed.
- **Generated projects**: `axon-gui init` requests `axon-gui[qt]` for PySide6 templates and `axon-gui[webview]` for pywebview templates; the vendored runtime also declares `qt` / `webview` extras and now copies `axon.hosts` (fixing pywebview projects that could not import `axon.hosts.pywebview`).
- **CI / release notes**: workflows and verifiers install the host extra (`uv sync --extra qt --extra dev` for Qt jobs, `-e "core-py[webview]"` for pywebview jobs), and release notes show both install commands.

### Verification

- Local (Linux): `python -m unittest tests.test_cli_packaging` 2/2; the `uv build` wheel imports `axon`, `axon.cli` and `axon.hosts.pywebview` with no PySide6 installed; `tests/run_web_tests.py` 76/76, `run_multi_window_tests.py` 42/42, `run_resilience_tests.py` 20/20, `run_media_tests.py` 11/11; `mypy --strict` and `typecheck_hosts.py` pass; `npx tsc --noEmit` and `npm run build` pass.

## 6.0.19

### New: MyGo (Go) host — the fifth host, with in-process Go controllers

- **Go kernel (`sdk/go`)**: new `Host` (`NewHost` / `NewHostWithCodec`, `Register` / `RegisterServer`, `DispatchLine` / `DispatchLineFor`, `Hello`, `SpawnRemote`); controllers register through a Go interface (`Server`: `Name` / `Methods` / `Props` / `Get` / `Set` / `Call`) or a reflected struct (`ServerOf`, method names `lowerFirst`). Adds `JSCall` / `JSGet` / `JSSet` / `InstallJS` (host → front end), `CodecEncode` / `CodecDecode` (gzip, ≥256KB, with `__axon_gz` escaping), and `SpawnRemote` (out-of-process controllers); error shapes match the Python/Rust kernels (`pythonCompat` rewrites to Python wording).
- **MyGo host (`hosts/go/mygo`)**: MyGo windows / event loop / protocol wiring — `open_window` / `windows`, 9 window-control operations and the 11-field window state, `screens`, cross-window `AxonCross` (`windows` / `call` / `broadcast` / `emit`, including fail-fast not-ready semantics), `AxonEvent` and `AxonStore`, `AxonHost` / `AxonHost.Command` services, `axon://` assets with Range (206/416/suffix seek), `loadFailed` event and `last_load`, `AxonEnv.ready` tracking, and `window.__axonHostEnv` injected after page load.
- **Front-end transport `MyGoTransport` (`core-js/lib/hosts/mygo.ts`)**: `window.mygo.call("Axon.Handle", rawJSON)` upward, `window.__axonSignal` / `window.__axonInbound` downward; exported from `index.ts`.
- **Verifier and example**: `hosts/go/mygo/cmd/axon-mygo` example (`Greeter` plus the `AXON_TEST_CONTROLLER=1` verification controller: `AxonEvent` / `PYAxonStoreSyncManager` / assets / big props / codec); `core-py/tests/web/index_mygo.html` (`AXON_VERIFY=1`, 53 checks, zero skipped, the same assertion set as Tauri); `AXON_MYGO_SECOND=1` / `AXON_MYGO_BAD=1` open a second / failing window; `AXON_VERIFY_JS` swaps the verification script.
- **Tests**: `sdk/go/host_test.go` (codec, host dispatch, pythonCompat error text) and `hosts/go/mygo/host_test.go` (env JSON, reflected controller, asset Range 206/416/suffix, load result); CI gains `go-host` (Ubuntu xvfb smoke + 53-check verifier), `go-host-windows` (WebView2 smoke + `verify_once.js`) and `go-host-macos` (WKWebView smoke), and `go-sdk` runs `go test`.
- **Capability boundary**: `Axon.caps` declares `window.control`, `asset`, `scheme.range` (plus `window.screens` when displays exist and `codec` when the codec channel is available); it does not declare `window.multi`, `window.frameless`, `window.drag`, `window.menu`, `tray`, `renderCrash` or sync calls; windows are host-created (`AXON_MYGO_SECOND=1` opens a second one).
- **Docs**: `docs/design/host-protocol.md` gains §12 Go/MyGo host, `docs/design/language-matrix.md` moves to v0.3 (MyGo package and Go kernel), and `hosts/README.md`, `spec/adding-a-host.md`, `README*.md`, `AxonDocs/web/guide/hosts.md` and its English page gain the MyGo column.

### Verification

- Local (Linux, Go 1.27.5, xvfb): `/opt/go1.27.5/bin/go test ./...` (`sdk/go` 3, `hosts/go/mygo` 2) passes; `go vet ./...` passes; `go build` succeeds; smoke `SMOKE PASS`; MyGo verifier **53 / 53**, 0 skipped; `npx tsc --noEmit` passes; `unittest` 14, `run_web_tests.py` 76/76, `run_multi_window_tests.py` 42/42, `run_resilience_tests.py` 20/20, `run_media_tests.py` 11/11, `run_host_caps_tests.py` 4/4, `mypy --strict` and `typecheck_hosts.py` pass.

## 6.0.18

### Changed: cross-window calls to a not-ready window now fail fast, with unified messages across all three hosts

- **Fail fast instead of waiting for the timeout**: while a window exists but its page has not finished `AxonInit()`, targeted calls (`AxonCross.call` / `AxonCross.emit_to` / host-side `runtime::call_js`) fail immediately rather than waiting out `timeout` or reporting a vague `cross_call_failed`. New error `AxonWindowNotReadyError` (`code="WINDOW_NOT_READY"`, extends `AxonNotConnectedError`), message ``窗口 `x` 还没有就绪（页面还没有完成 AxonInit）``; exported from Python, and the Rust host `InvokeError` type name matches.
- **Broadcast and events**: `broadcast` reports a not-ready window per entry as `{web, ok: false, error: "AxonWindowNotReadyError: …"}` without holding up other windows; `emit` skips not-ready windows (not counted); the pywebview broadcast result key is now `web` (was `webName`), matching the Python / Rust hosts.
- **Missing-window message unified**: calling a window that does not exist or has closed raises `AxonNotConnectedError` with message ``web `x` not found`` (host side: `窗口 x 不存在`).
- **Readiness flags**: Qt / pywebview use `AxonGUI._js_ready` (set on `AxonEnv.ready`, cleared on `loadStarted` / crash); the Tauri host keeps it per label in `Cross` (same semantics on all three hosts).
- **Design doc**: `docs/design/host-protocol.md` §5.3.

### Verification

- Local (Linux): `python -m unittest discover -s core-py/tests -p 'test_*.py'` passes (4 new cases); under xvfb `tests/run_multi_window_tests.py` 42/42 (5 new not-ready cases); `tests/run_pywebview_host_tests.py` 18/18; `tests/run_web_tests.py` 76/76, `run_resilience_tests.py` 20/20, `run_media_tests.py` 11/11, `run_host_caps_tests.py` 4/4; `cargo test -p axon-tauri-host --lib` 8/8; `tools/typecheck_hosts.py` (mypy --strict) passes; `core-js` `npx tsc --noEmit` passes.

## 6.0.17

### Fixed: verify script injected twice on Windows (two concurrent verify loops); Windows asset requests 404

- **One verify loop per document**: on Windows `on_page_load(Finished)` fires a second time for the same document; `VERIFY_SCRIPT` now carries a `window.__AXON_VERIFY_STARTED` guard so the second injection returns immediately and no two pollers call `window.__axonVerify()` concurrently (previously seen on the AxonDocs Windows client as example cards showing only one message and in-flight cards being skipped).
- **`setup` no longer `navigate`s a window already at the target URL**: WebView2 fires `Finished` again for a same-URL navigation too; when the window's current URL already equals the target (e.g. an app whose `tauri.conf.json` window `url` is `index.html`) the navigation is skipped.
- **Windows asset URLs accept both forms**: wry reverts `http://axon.localhost/asset/…` to `axon://localhost/asset/…` before handing it to the protocol handler; `assets::token_from_url` now accepts that form too (previously every `axon://` asset request on Windows returned 404, and the docs "binary over URL" card fetched only the 9-byte error body).
- **Tests**: two new unit tests in `assets.rs` (token parsing for the Windows reverted form and `serve`); new `hosts/rust/tauri/tests/verify_once.js`, with the `tauri-host-windows` job running `AXON_PAGE=index.html` to check that `window.__axonVerify` is called once per document; the `tauri-host` job gains `cargo test -p axon-tauri-host --lib`.
- **Design doc**: `docs/design/host-protocol.md` §11 (both asset URL forms, one verify loop per document).

### Verification

- Local (Linux): `cargo test -p axon-tauri-host --lib` 4/4; `cargo fmt --all --check` clean; `cargo clippy -p axon-tauri-host --all-targets -- -D warnings` clean; under xvfb `AXON_PAGE=index.html AXON_VERIFY=1 AXON_VERIFY_JS=hosts/rust/tauri/tests/verify_once.js` → `VERIFY PASS`.

## 6.0.16

### New: Rust-side host services on the Tauri host (windows / cross-window / events / store)

- **`axon_tauri_host::runtime`**: host services for Rust controllers — `windows()` / `has_window()`, `open_window(label, page, title, w, h)` / `close_window(label)` (dispatched to the main thread), `call_js` / `call_js_with_kwargs` / `get_js` / `set_js` (call a JS controller in a given window, blocking until reply or timeout), `broadcast_js` (per-window `{web, ok, value|error}`), `emit` / `emit_to` (push `AxonEvent` to web pages), `run_on_main_thread` / `is_main_thread` / `main_label`.
- **`axon_tauri_host::store`**: one table shared by Rust controllers and JS `AxonStore` — `createStore` registers a window, `set` writes and pushes `setFromPeer` to the windows holding the store (no loop), `read` / `write` for controllers. The private store table in `test_controller` moved here.
- **`axon_tauri_host::events`**: `events::on(event, listener)` receives events sent by JS `AxonEvent.dispatchPYEvent` (same meaning as Python `AxonEvent.add_listener`).
- **Configurable / auto-detected main window**: `AXON_MAIN_LABEL` names the main window (defaults to `main`, otherwise the first window that is not `second` / `bad`); `js::install` is installed on the main window only, and `web_name` is the window label.
- **Runtime-created windows** are automatically registered in the cross-window table and get `window.__axonHostEnv` injected in `on_page_load` (previously a window opened by `cross_open` was missing from `AxonCross.windows()` / `emit`).
- **`AXON_VERIFY_JS=<file>`**: with `AXON_VERIFY=1`, an application's own verification script is injected after page load (it defines `window.__axonVerify()`) and the host polls it and exits through `axon_verify_done`.
- **Fixed asset URLs on Windows**: `assets::from_bytes` / `from_file` now return `http://axon.localhost/asset/<token>/<name>` on Windows (WebView2 maps custom schemes to `http://<scheme>.localhost`); other platforms keep `axon://asset/…`.
- **Design doc**: `docs/design/host-protocol.md` gains §11 "Rust host runtime services".

### Verification

- Tauri host verifier (Linux xvfb, `index_tauri.html`): 53/53, 0 skipped; `cargo test -p axon-tauri-host` 2/2; `cargo clippy -p axon-tauri-host --all-targets -- -D warnings` clean; `cargo build -p axon-tauri-host` clean.
- The AxonDocs Rust client runs the whole docs example suite on these services (Linux Tauri client xvfb, `AXON_VERIFY_JS=scripts/verify_tauri.js`): 13 pages, 35 example cards, `VERIFY PASS`.

## 6.0.15

### New: pywebview host gains the window-shell primitives (S4)

- **Window control**: `window_control` grows from 5 operations to 24 (`minimize` / `maximize` / `restore` / `toggle_maximize` / `fullscreen` / `toggle_fullscreen` / `close` / `close_guard` / `confirm_close` / `always_on_top` / `set_title` / `show` / `hide` / `move_to` / `resize_to` / `move_by` / `set_bounds` / `center` / `activate` / `set_min_size` / `set_resizable` / `set_opacity` / `begin_system_move` / `system_menu`). `flash` / `skip_taskbar` / `set_max_size` raise `AxonCapabilityError`; `begin_system_move` / `system_menu` return `False` (the shell falls back to its JS path). `window.drag` / `window.menu` / `tray` are not declared; caps stay at six entries.
- **Window state**: `window_state` has the same 11 fields; on GTK `minimized` / `maximized` / `fullscreen` are read from Gdk state (other backends track events + control calls); `focused` is always `None` (no focus read-back); `window_control` on an unknown window now raises `AxonNotConnectedError` instead of returning silently.
- **Host events**: `windowState` (coalesced at 60ms), `windowCloseRequested` (blocked by the close guard), `windowClosed`; `close_guard` / `confirm_close` now work on pywebview.
- **`run_on_ui`**: GTK via `GLib.idle_add`, WinForms via `native.BeginInvoke`, inline on the UI thread; platforms with no dispatch entry (e.g. Cocoa) raise `AxonNotConnectedError` from other threads.
- **Fixed pywebview close hang**: the `js_bridge_call` thread still calls `evaluate_js` to deliver the reply after the api callback returns, and that call never returns once the GTK window is destroyed. The host now waits in the close sequence until the front-end api Promise settles (the `window.__axonHandleReplies` counter) before `window.destroy()`, and `_push` skips `evaluate_js` while closing.
- **Design docs**: `docs/design/host-protocol.md` §7/§10, `docs/design/ui-thread-and-shell.md` (S4 progress) and `docs/design/transport.md` updated; `hosts/python/host.py` notes the pywebview observation semantics.

### Verification

- Local (Linux offscreen, real WebEngine): front-end verifier Qt 76/76, pywebview 74/74 (`py/magic_gui*` is Qt-only and not run on pywebview); multi-window 37/37; resilience 20/0; media 11/0; host caps contract 4/0; pywebview host dispatch 18/0; pywebview real-window smoke 15/15.
- `AxonShell`: Qt `tests/verify.py` 24 checks (1 native-menu SKIP outside Windows); new `tests/verify_pywebview.py` 29/29 (real WebKitGTK + openbox).
- `mypy --strict` 26 files clean, `tools/typecheck_hosts.py` 31 files clean, `pyright` 0 errors, `tsc --noEmit` clean.

## 6.0.14

### Fixed: host capability declarations and `window_state` aligned across the three hosts

- **Removed the Tauri `window.state` cap**: it overlapped `window.control`, had no consumer and was not in the caps vocabulary; window control and state are covered by `window.control` alone. The Tauri verifier expectation set follows (`need` no longer lists it).
- **`window_state` is the same shape on all three hosts**: fields are `visible` / `minimized` / `maximized` / `fullscreen` / `focused` / `alwaysOnTop` / `resizable` / `x` / `y` / `width` / `height`; fields a backend cannot observe are `None`; an unknown window raises `AxonNotConnectedError`.
  - pywebview: removed the non-contract `exists`, renamed `on_top` to `alwaysOnTop`, added `resizable`; an unknown window now raises `AxonNotConnectedError` instead of returning `{"exists": False}`.
  - Tauri: renamed `on_top` to `alwaysOnTop`, added `resizable`, dropped the redundant `scale` (the scale factor is given by `screens()`).
- **Caps vocabulary**: `tray` is now in the fixed vocabulary (11 words); Qt / pywebview do not declare it (the caps contract test and the pywebview host smoke assert `"tray" not in caps`). Tauri's conditional `tray` declaration is unchanged.
- Design doc `docs/design/host-protocol.md` §7 expanded into a three-host (Qt / pywebview / Tauri 2) capability matrix with the `window_state` / `screens()` field shapes; `spec/adding-a-host.md` vocabulary updated; the tray token in `ui-thread-and-shell.md` is now `tray`.

### Verification

- Local (Linux offscreen, real WebEngine, `axon-gui` 6.0.14): front-end verifier 76/76, multi-window 37/37, resilience 20/0, media 11/0, caps contract 4/4, pywebview host 15/15; `mypy --strict` 31 files clean.
- Tauri host verifier (Linux xvfb): 53/53, 0 skipped (`window/state_geometry` now asserts `alwaysOnTop` / `resizable`; `__axonExpectedCaps` drops `window.state` and widens `forbid` to frameless/drag/menu/renderCrash); `cargo build --release` clean.

## 6.0.13

### New: Tauri host aligned with the Python host

- **`axon://` assets**: the Tauri host now supports `AxonAsset` (in-memory / on-disk) and `axon://asset/<token>/<name>`, including Range requests (206 partial content, 416 out of range); adds the `asset` and `scheme.range` caps.
- **Window info**: `window.screens` (with work areas), geometry fields in `window_state`, the `loadFailed` event and the `last_load` record (a failed load is no longer treated as loaded).
- **Error wording**: matches the Python host (`RuntimeError: Property … of Controller … of Web … not found` / `Controller … of Web … not found`, with a `Traceback` first line in `detail`). The translation lives at the host dispatch boundary; the Rust SDK keeps kernel protocol errors verbatim (conformance unchanged).
- **Verifier bed**: the Tauri host runs the same front-end verifier bed: 53/53, zero skipped (new `window/screens`, `window/state_geometry`, `load/last_load`, `load/last_load_failed`).

### Dependencies

- core-js dev dependencies: `@types/node` 26.6.12, `vite` 8.4.2.

### Verification

- Local (Linux offscreen, real WebEngine): front-end verifier 76/76, multi-window 37/37, resilience 20/0, media 11/0.
- Tauri host verifier (Linux xvfb): 53/53, 0 skipped; Rust SDK conformance 22/0 single controller, 27/0 multi controller; `cargo clippy -D warnings` clean; `mypy --strict` 31 files clean, `tsc --noEmit` clean.

## 6.0.12

### New: window shell primitives (Qt host)

- **Frameless windows**: `AxonGUIOptions.frameless` sets `FramelessWindowHint`; `resize_border` sets the resize border width. Before this only the pywebview host could open frameless windows.
- **Self-drawn titlebar drag regions**: `set_drag_regions` + Windows `WM_NCHITTEST` (`HTCAPTION`); `window.drag` is back in the Qt host caps.
- **Native menus**: `popup_menu` / `close_menu` / `system_menu` (`QMenu`, selection comes back as a `windowMenu` event); `window.menu` is back in the Qt host caps.
- **`window_control` now has 27 ops** (`set_title` / `set_min_size` / `set_max_size` / `set_resizable` / `show` / `hide` / `activate` / `center` / `set_bounds` / `move_to` / `resize_to` / `move_by` / `close_guard` / `confirm_close` / `begin_system_move` / `system_menu` …); `window_state` gained `alwaysOnTop` / `resizable`; `screens()` gained the work area (`workX` / `workY` / `workWidth` / `workHeight`).
- **Host events**: `windowState` (60ms coalesced), `windowCloseRequested` (close guard blocked the close), `windowMenu` (menu selection), `windowClosed` (window really closed).
- `AxonHost.register_controller(controller, web_name="*", id=None)`: controllers can be registered per window (`Axon.Window` is registered by web_name).

### Verification

- Locally (Linux offscreen, real WebEngine): web suite 76/76, multi-window 37/37 (new: `host/frameless-window`, `shell/drag-regions`, `shell/menu-event`, `shell/close-guard`, `shell/close-confirm`), resilience 20/0, media 11/0.
- Host caps contract 4/4; pywebview host smoke 15/15; `mypy --strict` and `pyright` clean.
- `axon-shell` 0.5 self-verify: 24 pass (3 new: `hostwindow/state`, `hostwindow/maximize`, `hostwindow/close`).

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


