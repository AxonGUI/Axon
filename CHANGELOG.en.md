## [Unreleased]

- **Removed the false `sync` capability**: the Qt host used to advertise `sync` (synchronous JS→host calls) in `Axon.caps`, but the framework never implemented it — JS→host is Promise-based and host→JS is the async `js::call`. It is now gone from `QT_CAPS`, the capability vocabulary and the contract test, and the docs matrix drops the row; `caps/qt_active_and_sync` now asserts `sync` is in neither `QT_CAPS` nor the vocabulary, so it cannot be re-declared without an implementation.

## [6.0.7] - 2026-12-14

- **Unified host-adapter layout**: Python hosts are now packages — `axon/hosts/qt/` (including `magicgui.py`) and `axon/hosts/pywebview/`, with import paths unchanged; the native host moved to `hosts/rust/tauri/`; front-end transports moved to `core-js/lib/hosts/{qt,pywebview,tauri}.ts`. `hosts/README.md` is the index.
- **New extension guide**: `spec/adding-a-host.md` — how to add a host (Python adapter / front-end transport / native host as a pair, caps discipline, three-layer acceptance) and a controller SDK for a new language (protocol shape, 22+5 conformance checks, CI and docs).
- No behaviour change: web 76/76, multi-window 32/32, caps contract 4/4, pywebview host 13/13.

## [6.0.6] - 2026-12-14

- **Tauri host is now cross-platform**: CI gained Windows (WebView2) and macOS (WKWebView) window-smoke jobs; `SMOKE PASS` has been observed on Linux (WebKitGTK + xvfb), Windows and macOS. Windows now uses `http://axon.localhost/index.html` for the custom protocol, and `icons/icon.ico` was added for the Windows resource step.
- **Window control**: host commands `axon_window_control` (`hide`/`show`/`maximize`/`unmaximize`/`fullscreen`/`minimize`/`close`/`focus`) and `axon_window_state` (`visible`/`maximized`/`fullscreen`/`focused`); the smoke asserts a `hide` → `show` round trip and does not rely on maximize under xvfb (no window manager).
- **Tray**: the host tries to create a tray at startup and only declares `tray` in `Axon.caps` when it succeeded; Linux containers without appindicator degrade gracefully.
- **Packaging**: new `tauri-bundle` job runs `tauri build --bundles deb` and checks the artifact (3.31 MiB locally).
- Known limit: JS→host synchronous calls remain unsupported on Tauri (webview IPC is Promise-based; the main thread cannot block), so `sync` is not in caps.

## [6.0.5] - 2026-12-13

- **Cross-window support in the Tauri host**: `AxonCross.windows()` / `call` / `broadcast` / `emit` now work. The host keeps a window registry; cross-window calls are delivered through `__axonInbound` and the page's reply wakes the waiting thread via `axon_return` (10 s default timeout). Windows are created by the host (the example opens a second one with `AXON_TAURI_SECOND=1`); the JS side cannot open windows on its own.
- The smoke test gained four assertions: `windows()`, cross-window `call`, `broadcast` and `emit` (the CI `tauri-host` job now opens two windows).

## [6.0.4] - 2026-12-13

- **Tauri 2 + Rust host (experimental)**: new `hosts/tauri` — the window comes from Tauri (WebKitGTK / WebView2 / WKWebView), controllers are written in Rust with `#[axon::controller]` from `sdk/rust`, and the front end uses the new `TauriTransport` (`invoke("axon_handle")` up, `__axonSignal("reply")` down).
- The Rust controller SDK now exposes `Host`: `Host::new(controllers)` / `hello()` / `dispatch_line(line)`, shared by the stdio `serve()` and the Tauri host. `dispatch_line` accepts both the stdio shape (`id/controller/op/name`) and the graphical-host shape (`call_id/controller_id/type/prop`).
- Controller → front end: `axon_controller::js::call(...)` (the host `install`s a pusher, the page replies through `axon_return` and wakes the waiting thread, 5 s timeout); dispatch runs on a worker thread so a controller waiting on the front end cannot wedge the IPC thread.
- **Large-string compression**: `sdk/rust/axon-controller/src/codec.rs` mirrors `AxonCodec.py` rule for rule (`__axon_gz`/`__axon_esc`, 256KB threshold, 0.9 ratio); `Host::with_codec()` decodes arguments and encodes replies, and the Tauri host declares `caps = ["codec"]`.
- Scope: single window, `call` / `get` / `set`, async replies, two-way calls and large-string compression; no sync calls, multi-window or tray. CI gained a `tauri-host` job (xvfb window smoke, asserts `SMOKE PASS`).

## [6.0.3] - 2026-12-12

- **`axon-gui init -t pywebview`**: a template's `deps` now land in the generated `pyproject.toml` (the pywebview template installs `pywebview>=6.2`, never `axon-shell`).

## [6.0.2] - 2026-12-12

### Fixed

- pywebview's `window_state` no longer fabricates state: `visible` / `focused` / `minimized` / `maximized` / `fullscreen` return `null` on pywebview (only geometry and on-top are readable there). It used to fall back to `getattr(..., False)`, so apps read "unknown" as "not minimized / not focused". Qt is unchanged and reads all of them.
- Tests: `caps_and_frameless` was never registered in `CHECKS` (a dead test), and it called `screens()` after the fake `webview` module had been removed. Both fixed; host unit checks 12 -> 13.

## [6.0.1] - 2026-12-12

### Added

- A contract test for the host capability table (`tests/run_host_caps_tests.py`): the cap vocabulary is fixed, both hosts must match the documented matrix exactly, and anything declared unsupported must raise `AxonCapabilityError`. CI runs it in the type-check job.
- The host capability page gained a "keeping the table honest" section (zh/en) with the order for adding a capability: test expectations → host constant → docs matrix.

### Verified

- 76 / 76 assertions, 12 / 12 host unit checks, 4 / 4 capability contracts; mypy on 31 files.

## [6.0.0] - 2026-12-11

6.0 marks the "replaceable host" architecture landing: the same frontend and controllers run on
the Qt host and on pywebview (WebKitGTK / WebView2 / WKWebView), with `Axon.caps` telling the
app what the host can do instead of guessing.

### Added

- **`Axon.caps`: read the host capability list synchronously from the frontend**. The backend
  exposes it as `AxonEnv.caps` (the active host's `caps()`, falling back to the Qt set); the
  frontend caches it once the channel connects and `Axon.caps` returns a read-only array. An
  older backend yields an empty array. In plain-web mode nothing throws — "nothing is possible"
  is the correct answer.
- **pywebview host**: `axon.hosts.PyWebviewHost` (`register_controller` / `open_window` with
  `frameless` / `close_window` / `windows` / `eval` / `on` / `off` / `window_control` /
  `window_state` / `screens`), `PyWebviewTransport` and `AxonBridge`; each of Linux WebKitGTK,
  Windows WebView2 and macOS WKWebView has a real-window smoke job.
- **Diagnosable failed loads**: pywebview probes the URL before opening (existence for `file://`,
  connectivity for `http(s)`); a failure dispatches `loadFailed` and leaves
  `host.last_load(name)["ok"]` as `False`; only `loaded` turns it `True`.

### Fixed

- **pywebview `window_control` silently no-op'd**: anything outside the 5 supported operations now
  raises `AxonCapabilityError`, so the app sees "this host cannot do that" immediately.

### Breaking (relative to 5.8.17)

- Package versions align: Python **6.0.0**, npm **2.0.0** (`axon-gui`). The removals already
  shipped in 5.8.17 (`window.tray` / `window.devtools` / `window.drag` / `set_drag_regions`)
  stay removed; `Axon.caps` is the source of truth for capabilities.

## [5.8.17] - 2026-12-11

Capability table tightened: if it is declared, it is implemented; if it is not implemented, it is
not declared.

### Added

- pywebview host gains `frameless` pass-through, `window_state` (geometry + focus) and `screens()`.

### Changed

- Removed `window.tray` / `window.devtools` / `window.drag` and `set_drag_regions`: Qt and
  pywebview each implement only half, and keeping the declarations only made apps assume they
  worked. The extension path lives in `docs/design/host-protocol.md` §10.
- The Qt host no longer declares `window.frameless` (Qt has no frameless entry point).
- `AxonEnv.caps` now returns the active host's `caps()`, falling back to the Qt set.

## [5.8.16] - 2026-12-10

### Fixed

- **Controller registration API that did not exist**: the C#/Rust pages and both SDK READMEs
  used `AxonGUI.remoteControllers(...)`, which the framework never had. They now show
  `AxonController.register(RemoteController("Echo", ...))`.
- **Go controllers could drop the last response when stdin closed**: `Serve` returned while
  in-flight handlers were still writing to stdio. It now waits for them before returning.
- **Single-controller default routing differed per language**: Rust/C# reported an empty-name
  error when a request omitted `controller`, while Node/Go routed to the only controller in the
  process. All four SDKs now behave the same, and the multi-controller error names the count.
- **Noise in the hello message**: Rust/C# added `"type": "hello"`, unlike Node/Go; removed.

### Changed

- Two new routing assertions (`routing/default_controller`, `multi/requires_controller`), so the
  suite now reports 22 / 22 single-controller and 27 / 27 multi-controller, green in all four SDKs.
- The suite itself: `--help` documents the environment variables, spawn failures produce a
  readable error, and non-protocol stdout lines produce one warning and are skipped.
- CI: Rust jobs run `cargo fmt --check` and `cargo clippy -D warnings`; the .NET job uses
  `-warnaserror`; Rust `target/` and .NET `bin/`/`obj/` are no longer tracked.

## [5.8.14] - 2026-12-09

### Added

- **C# / .NET controller SDK** (`sdk/dotnet/`, .NET 8): `Controller.Serve(params object[])`
  hosts several controllers in one process; members are lower-cased (override with `[AxonName]`),
  arguments are converted explicitly, keyword arguments bind by parameter name, protocol errors
  use `AxonInvokeError`. Conformance: 21 / 21 single and 25 / 25 multi
  (`AXON_CONFORMANCE_PROFILE=csharp`). New `dotnet-sdk` CI job.

### Changed

- Conformance's traceback assertion is per language (Node checks the method name, others require
  non-empty); Release builds inline small C# frames.

## 5.8.15

- **New Rust controller SDK** (`sdk/rust/`): the `#[axon::controller]` macro derives dispatch from an `impl` block — plain `#[axon]` methods, `#[axon(name = …)]` renames, `#[axon(get = …, set = …)]` properties; `axon_controller::serve(vec![Box::new(Echo::new())])` starts the protocol loop. 21 / 21 single-controller and 25 / 25 multi-controller, on par with Node / Go / C#.

## [5.8.13] - 2026-12-09

### Fixed

- **Protocol-level errors now use `AxonInvokeError` in both SDKs.** Node used to report
  `method_not_found` / `property_not_found` / `property_is_method` as `Error`, while Go reported
  `AxonInvokeError` with the type name repeated in the message. Both now send
  `type: "AxonInvokeError"` with a `kind: name` message (`kwargs_unsupported` /
  `variadic_unsupported` follow the same rule), so the frontend's `type` no longer depends on the
  controller language.
- **`set` responses always carry `"value": null`.** Go used `omitempty` and dropped it entirely, so
  the frontend saw `undefined`; Node already sent an explicit `null`.

### Tests

- Conformance suite grew to 21 checks (single) / 25 (multi): new `error/protocol_type` and
  `set/returns_null`, green for Node and Go; both mutation-tested.



### Fixed

- **Controller SDK semantics after a design review** (Node and Go, all "fail loudly instead of
  silently"): Node now rejects a read of a missing property with `property_not_found` (was a silent
  `null`) and an assignment to a method name with `property_is_method` (was overwriting the method);
  properties are classified from descriptors, so getters are no longer invoked at startup
  (side effects or a throwing getter can no longer kill `hello`); a return value that cannot be
  JSON-encoded becomes `AxonEncodeError` instead of crashing the process. Go requires a pointer
  controller (`&Echo{}`; a value silently mutated a copy), rejects `kwargs` explicitly (was silenced),
  fails `Serve` on a field/method name collision (the method silently won) and rejects fractional
  numbers for integer parameters (was truncating); `axon:"-"` hides a field. Both SDKs now separate
  `property_not_found` from `property_is_method` (Go used to answer `method_not_found` for both).

### Breaking

- Go `Serve(Shop{})` (value) is rejected; use `Serve(&Shop{})`. Go controllers reject `kwargs`.
- Node `await Axon.Ctrl.noSuchProp` now throws `property_not_found` (was `null`); assigning to a
  method name throws `property_is_method` (was overwriting). The SDKs shipped only on 12-08.

### Tests

- Conformance suite grew to 19 checks (single) / 23 (multi), run for both Node and Go: new
  `error/property_not_found`, `error/set_method`, `call/big_payload` (1 MiB round trip) and
  `call/kwargs` (Node accepts, Go rejects loudly). Each new assertion was mutation-tested.

## [5.8.11] - 2026-12-09

### Added

- **Protocol v2: several controllers in one controller process.** Node writes
  `serve(new Echo(), new Math())`, Go writes `axon.Serve(&Echo{}, &Math{})`; hello reports a
  `controllers` map and requests carry a `controller` field. The host still accepts v1 processes,
  so old SDKs keep working unchanged.
- **The controller SDK is now its own npm package, `axon-controller`** (0.1.0):
  `import { serve } from "axon-controller"`, conformance via `npx axon-conformance`. Neither the
  host nor the frontend depends on it — it is optional.
- **Node single-file executable (SEA):** `sdk/node/build-sea.mjs` bundles a controller and the
  Node runtime into one ~121 MB file, registered with zero args, the same shape as a `go build`
  artifact. The script re-signs ad-hoc on macOS.

### Breaking

- `axon-gui` no longer exports `axon-gui/controller` (since 1.5.9). The SDK has only existed since
  12-08, so no known consumers; migrating means importing from `axon-controller`.
- `RemoteController`'s `id` is optional: a same-named controller takes `__axon_controller_id__` or
  its class name, and `id` is optional on `AxonController.register` and `RemoteControllers` too.

### Tests

- Conformance suite 15/15 (one controller), 19/19 (several); run against Node, Go, and the Node
  SEA artifact.
- Web bed 72/72 (single controller, Python/Node/Go) and 74/74 (multi-controller, Node/Go).

## [5.8.10] - 2026-12-09

### Fixed

- **Conformance suite accepts compiled controllers**: `conformance.mjs` used to require at least
  one argument after the command, so a zero-arg binary such as `node conformance.mjs ./axon-echo`
  exited with the usage error (rc=2). It now only checks that a command was given; args are
  optional, so Go/Rust-style compiled SDKs can be verified as-is.

### Docs

- The Go page now shows registering a compiled binary (`RemoteController("Echo", "./echo", [])`)
  and running the conformance suite against a zero-arg binary.

## [5.8.9] - 2026-12-09

### Added

- **Go SDK** at `github.com/AxonGUI/Axon/sdk/go`: `axon.Serve(&Controller{})` exposes a Go
  struct as an Axon controller. Exported methods/fields are registered automatically
  (first letter lowercased; `axon:"name"` renames a field), a method returning `error`
  surfaces as an exception, and `string`/number/`bool`/slice/map parameters are coerced
  to the method signature. Ships `sdk/go/echo` plus CI: `go vet`, `go build`, the protocol
  conformance suite, and one web-bed run with the controller swapped to a Go process.

### Tests

- Web bed 72/72 with Python, Node and Go echo controllers respectively; conformance
  suite 14/14 (`AXON_CONFORMANCE_PROFILE=go` only relaxes the traceback method-name shape).

## [5.8.8] - 2026-12-09

### Added

- **Out-of-process controllers (protocol v1).** `axon.RemoteController` registers a child
  process as an ordinary controller:
  `AxonController.register(RemoteController("Echo", "node", ["sdk/node/echo.mjs"]), id="Echo")`.
  The frontend's `await Axon.Echo.add(1, 2)` has exactly the same semantics as an in-process
  Python controller — methods, async results, property get/set, exceptions, timeouts and
  process exit. Property reads go through the async channel, so the Qt main thread never
  blocks on a round trip to the child.
- **A language-neutral wire format.** `spec/controller-v1.md` defines the stdio JSONL
  framing, the hello handshake, `call/get/set` requests and `ok/error` responses. The
  protocol version is independent of the package version and only bumps when the semantics
  break.
- **Node SDK.** `import { serve } from "axon-gui/controller"` (a new subpath export in the
  npm package). Class methods are discovered automatically; `this` binding, async return
  values and `type/message/traceback` error payloads are covered.

### Tests

- The suite grows from 65 to 72: seven `remote/*` assertions (call / async / slow /
  property get / property set / set verified through a **remote method** / remote exception).
  The same assertions can be re-run with the controller swapped for a Node process
  (`AXON_REMOTE_ECHO=node`), proving no frontend change is needed.
- The SDK ships its own Qt-free conformance suite `core-js/sdk/node/conformance.mjs`
  (14 assertions). Mutation check: removing the remote branch in `_dispatch` turns
  `remote/getVar` and `remote/setVar_visible` red.

### Docs

- Added `spec/controller-v1.md`, the single source of truth for the wire format.

## [5.8.7] - 2026-12-02

### Added

- **The handshake now carries a protocol version.** The backend exposes
  `AxonEnv.PROTOCOL_VERSION` (currently `1`) and a read-only property
  `supports_protocol_version`. A value of `0`/absent means "old backend". The number
  describes the **direction table**, not the wire format: the compression markers never
  changed shape, only which directions use them — numbering the wire format would yield the
  same value every time and prove nothing.

### Fixed

- **A new frontend talking to an old backend used to send blocks it could not decode.**
  The frontend only checked `supports_codec`, which backends as old as 5.8.3 also answer with
  `true`, so compressed JS return values were sent to a backend that cannot unpack them. With
  protocol version `< 1` the frontend now leaves compression off, never re-sends `codec(true)`,
  and logs one console warning about the mismatch.
- **Compressed replies are gated on the version too**: `_retCodec` now requires
  `supports_codec_ret` **and** protocol version `>= 1`.

### Tests

- Test bed 63 → 65: `protocol/version_parity` (the Python and JS `PROTOCOL_VERSION` constants
  must match) and `protocol/mixed_handshake` (pretend the backend has no version, confirm the
  frontend stays uncompressed and does not re-announce `codec(true)`, then confirm it comes
  back after restoring).

### Docs

- New "Frontend and backend version mismatch" section (zh/en `guide/troubleshooting`): what a
  `0` reading means, the shape of the console warning, and the symptom — a wrong shape for
  large values rather than an error.

## [5.8.6] - 2026-12-02

### Fixed

- **A failed load was treated as a successful one**: the `ok` argument of `loadFinished(ok)` was
  never captured, so a 404 / unreachable page still marked the window as loaded and the only
  symptom left was "the channel never becomes ready". The window now records
  `last_load = {"ok", "url"}`, stays un-loaded on failure, and dispatches a `loadFailed` event
  (payload carries `webName` and `url`).
- **Crash reports lacked context**: `last_crash` only had `status`/`exitCode`/`normal`, which does
  not tell you *which* window crashed when several are open. It now carries `webName` and `url`.

- **Reject payloads are now "one readable line + full traceback"**: Python used to send
  `traceback.format_exc()` verbatim, so `e.message` was a multi-line block starting with
  `Traceback (most recent call last):` and the useful line sat at the very end. The first line is
  now a summary such as `ValueError: ...`, the full traceback follows it, and the frontend's
  `AxonRemoteError.message` takes the first line while the new `detail` field keeps the rest.

### Tests

- Web suite 61 → 63: `js2py/unknown_method`, `js2py/unknown_property` (an unknown method or
  property must reject as `AxonRemoteError`/`REMOTE`, with a single-line `message` containing
  `RuntimeError: Property ... not found` and the full traceback in `detail`).
- Multi-window harness 18 → 21: `load/failure-recorded`, `load/failure-not-ready`,
  `load/failure-event` — a window is opened against a URL that cannot load and all three facts are
  checked; the latter two fail once the fix is removed.

### Docs

- New guide page "Blank window, crashes & load failures" (zh + en) explaining what `last_load`,
  `last_crash`, `loadFailed` and `loadFinished` each answer.

## [5.8.5] - 2026-12-02

### Fixed

- **Property reads (`type=get`) were never compressed and could be mis-decoded**: the JS side
  `returnReceiverDecoded` decodes **every** resolve, but on the Python side only method calls went
  through `_maybe_encode` — the property branch was missed. So (1) large property values always
  crossed as plain text, and (2) a property returning a single-key object
  `{"__axon_gz": "<valid base64>"}` was genuinely gunzipped by the front end, so the reader got
  something other than the original object. Property reads now share the method-call encoding path.

### Changed

- A failed decode on the JS side is no longer silent: the raw value is still passed through (one bad
  block must not kill the call), but a `console.warn` is emitted so that "what you got is not the
  original value" is visible while debugging.

### Tests

- Test bed 56 → 58: `codec/const_parity` (the TS constants must equal the Python ones — behavioural
  assertions read Python's own constants, so a JS-side drift would never go red) and
  `env/installed_matches_source` (the `axon-gui` in the venv must match the source version, so the
  suite cannot silently test old code).
- Test bed 58 → 60: `codec/getvar_big_prop` (large property value arrives intact) and
  `codec/getvar_escaped_prop` (a property whose key collides with the marker must not be
  mis-decoded; it goes red without the fix).

## 5.8.3

- `await Axon.<controller>` no longer trips over the Proxy `then` hook (the controller-level Proxy returns `undefined` for `then` and Symbols, so `await Axon.Controller` resolves to the controller itself; property reads such as `await Axon.Controller.prop` behave as before).

## [5.8.4] - 2026-12-02

### Fixed

- **Large arguments from Python to JavaScript reached user functions as a compressed block**: since
  5.4.3, string arguments ≥256KB were gzipped into `{"__axon_gz": ...}`, but the front end never
  decompressed them, so the user function received that dictionary (`typeof x` was `object` and
  `x.length` was `undefined`). `AxonPYCallHandler.onCall` now decodes before dispatch, covering both
  positional arguments and kwargs.
- **Return values of JS methods are compressed too**: previously only the "Python result" direction
  was compressed, so large return values from JS methods crossed as plain JSON. A new capability flag
  `supports_codec_ret` gates it — it is enabled only when the backend declares it can decode return
  values (5.8.4 and later), so mixed old/new pairings fall back to plain text instead of shipping
  blocks the other side cannot read.

### Tests

- Suite 55 → 56: added `codec/py2js_large_arg` (Python passes a 2MB argument; JS must receive a
  string). `codec/js2py_return_intact` is now a real assertion rather than a length-only check
  (a missing `decode` yields a dictionary).

# Changelog

Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions use
`MAJOR.MINOR.PATCH`. Python package `axon-gui` (module `axon`), npm package `axon-gui`.

<p align="center"><a href="CHANGELOG.md">简体中文</a> · <b>English</b></p>

## [5.8.2] - 2026-11-28

### Added

- **Python 3.15 support**: on 3.15.2 the suites pass (49/49 web, 18/18 multi-window,
  20/20 crash-recovery, 11/11 media/Range) and the CI matrix now covers 3.12 / 3.13 / 3.14 / 3.15.
  The install metadata is unchanged (`>=3.12,<3.16`, the upper bound matches PySide6's wheels).

## [5.8.1] - 2026-11-28

### Added

- **Range support on `axon://`**: `<video src="axon://…">` can seek, stream progressively and resume
  downloads. When the media stack sends `Range: bytes=…` the framework answers `206 Partial Content`
  with a `Content-Range` header; the slicing itself is done by QtWebEngine (it seeks the reply device
  to the range start and reads only the requested length). The framework covers two edges: an
  out-of-bounds range is failed early with `400` (otherwise Qt seeks past EOF and aborts the renderer
  process), and a suffix range (`bytes=-N`) seeks the device itself. Multi-range requests are not
  implemented as multipart and fall back to a full `200`, which RFC 7233 allows.

### Verified

- New `core-py/tests/run_media_tests.py` (11 checks: a real `<video>` for metadata / `seekable` /
  seek to 65% / playback after seek, plus byte-level checks for `bytes=0-99`, `1000-1099`, `-50`, and
  an out-of-bounds range that must not crash), wired into `ci.yml` (three Python versions) and
  `macos.yml` (two architectures).

## [5.8.0] - 2026-11-27

### Added

- **Crash recovery**: when the render process dies (crash or kill), pending Python → JS calls settle
  immediately with `AxonChannelLostError` (`code = "CHANNEL_LOST"`) instead of hanging forever, and a
  `renderProcessCrashed` event is dispatched (`{webName, status, exitCode, failedCalls, willReload}`).
  The page reloads automatically by default, with the crash counter reset after 5 stable seconds.
  `AxonGUIOptions` gains `crash_recovery` (`"reload"` by default, `"none"` to take over) and
  `crash_reload_limit` (3 by default).
- **Disconnect semantics**: on `pagehide` / `beforeunload` the JS side rejects every in-flight promise
  with `AxonChannelLostError` and the channel status becomes
  `{connected: false, reason: "page-unloaded"}`.
- New exports: `AxonChannelLostError` and `markChannelDisconnected()` on the JS side,
  `AxonChannelLostError` and `fail_pending_for()` on the Python side.

### Fixed

- Pending calls are now settled with `AxonNotConnectedError` when a window closes (previously they
  waited for `destroyed`, which `processEvents()` never delivers — DeferredDelete is not processed).

## [5.7.3] - 2026-11-27

### Added

- **Python 3.13 / 3.14 support**: `requires-python = ">=3.12,<3.16"` (the upper bound matches what
  PySide6 actually publishes), with CI covering 3.12 / 3.13 / 3.14.

### Fixed

- **Process abort on 3.14 after closing a window** (`Must be called on Chrome_UIThread; actually called
  on Unknown Thread`): a closed window was only removed from the registry, not destroyed, so
  `QWebEngineView`'s C++ destructor waited for Python GC — and collecting on a worker thread calls
  Chromium off the GUI thread. `closeEvent` now does `setParent(None)` + `deleteLater()` and keeps a
  reference until Qt emits `destroyed` on the main thread.

## [5.7.2] - 2026-11-27

### Changed (dependencies)

- `PySide6>=6.7,<7.0` (previously unbounded); `setuptools>=77`; new `dev` extra (`mypy>=2.4,<3`).
- Frontend: TypeScript 7 / Vite 8 / vite-plugin-dts 5 / uuid 14. Vite 8 (rolldown) no longer installs
  esbuild transitively, so it is an explicit devDependency; npm `engines.node >= 20.16`.
- CI: Actions bumped to checkout v7 / setup-node v7 / setup-python v7 / upload-artifact v7 /
  download-artifact v8 / configure-pages v6 / upload-pages-artifact v5 / deploy-pages v5 /
  gh-release v3; `setup-uv` is pinned to `v10.4.0` (it has no floating `v10` major tag).

## [5.7.1] - 2026-11-26

### Added

- **`AxonInit()` now returns `mode: "app" | "web"`**: the dual-mode check collapses from
  `status.ready ? "backend available" : "plain web page"` to a single `if (status.mode === "web")`.
  It is sugar for `ready ? "app" : "web"` — look at `connected` / `reason` when you need the in-between
  state ("channel up, objects not all there").
- **`axon-gui types --ts-out`**: the proper name for the TypeScript output flag, symmetric with
  `--py-out`; `--out` / `-o` remain aliases (all three produce identical files).

## [5.7.0] - 2026-11-26

### Changed (breaking — aligns both sides)

- **Errors are Error subclasses**: JS gains `AxonError` / `AxonTimeoutError` / `AxonNotConnectedError` /
  `AxonRemoteError` (each with a stable `code`), and `catch (e)` always receives an `Error` (a few paths used to
  `reject("string")`, where `e.message` was undefined). Python gains `AxonError` / `AxonTimeoutError` /
  `AxonNotConnectedError`; `JSRuntimeError` now extends `AxonError`, and `AxonTimeoutError` also extends the builtin
  `TimeoutError` so existing `except TimeoutError` keeps working.
- **`store.get(name)` means the same on both sides**: JS returned the property object while Python returned the value;
  now both return the **value**. Use `store.prop(name)` when you need the property object (e.g. to write back).
  `await store.get(name)` still works.
- **One way to list windows**: `AxonGUI.get_web_names()` removed in favour of `AxonGUI.windows()`
  (`AxonCross.windows()` returns the same).
- **`AxonAsset` keeps only class methods**: the module-level `asset_url()` / `asset_url_from_file()` are gone; use
  `AxonAsset.from_bytes()` / `AxonAsset.from_file()`.

## [5.6.2] - 2026-11-26

### Changed

- Replaced `--skip-ts` / `--skip-py` with a positive selector **`--only ts|py|both`** (default `both`). Negative flags
  do not scale: every new artifact needs another `--skip-*`, while `--only` stays linear and reads as intent
  ("I only want TS" instead of "I do not want Python").
- `--skip-ts` / `--skip-py` are gone (5.6.x shipped minutes ago, no known users). Equivalents: `--skip-py` →
  `--only ts`, `--skip-ts` → `--only py`.

## [5.6.1] - 2026-11-26

### Fixed

- `axon-gui types --skip-ts/--skip-py` were rejected by the top-level argparse (`unrecognized arguments`). The
  `types` arguments now go straight to the generator's own parser instead of being declared twice (the stale duplicate
  declaration is gone).
- The wheel did not contain `axon/typecodegen/extract_js.mjs`, so `--js` failed with `Cannot find module` for installed
  packages. `package-data` now includes `typecodegen/*.mjs`.

## [5.6.0] - 2026-11-26

### Changed

- `axon-gui types` now generates **both directions by default**: `web/src/axon.generated.ts`
  (Python controllers → TS) and `controller/js_controllers.py` (frontend controllers → Python). Previously the second
  file only appeared with `--js`, which made it look like one-way generation.
- New `--skip-ts` / `--skip-py` to generate a single side; `--out` / `--py-out` still set the paths.
- When run from a frontend directory such as `web/`, the project root (the parent that has `controller/`) is used as
  the base, so templates no longer pass `--controllers ../controller --out src/...`.
- The frontend source location is auto-detected (`web/src` → `src` → `web` → `app`); when nothing is found the Python
  stub is emitted empty with a note on stderr instead of failing silently.

### Fixed

- The project root is added to `sys.path` before generating the Python stub, otherwise `controller` cannot be
  imported when running from `web/`.

## [5.5.2] - 2026-11-26

### Fixed

- `--controllers` also accepts a **file path** (`./controller/app.py`); a missing path now raises a clear error
  instead of `TypeError: the 'package' argument is required`.
- Without `typescript` installed, the regex fallback treated `AxonController.register(` itself as a member, so the
  generated stub gained a bogus `register("DocsJS", {...}, mirror, payload)` method. It now scans the object literal
  with brace/paren awareness and only reports real members (including properties and `async` methods).
- Default Python stub output moved from `controller/js_controllers.pyi` to
  **`controller/js_controllers.py`**: the file contains a runnable `connect()`, and a `.pyi` is never imported, so
  `from controller.js_controllers import connect` used to raise ImportError.

## [5.5.1] - 2026-11-26

### Fixed

- `axon-gui types --controllers` now accepts a **path** (`--controllers ../controller`). Before it took a module name
  and had to run from a directory that could import it; templates and the Vite plugin both run inside `web/`, so
  `types:check` failed.
- Generated files no longer embed a "source" line (it recorded a relative path, which changed with the working
  directory), so the same file passes `--check` from the repo root, from `web/` and in CI.

## [5.5.0] - 2026-11-26

### Added

- **Generated types on both sides** (`axon-gui types`):
  - **Python controllers → TypeScript**: reflects classes registered with `@AxonController` (annotations resolved via
    `typing.get_type_hints`; supports primitives, containers, `Optional`, `Literal`, `TypedDict`, dataclasses,
    pydantic models and `Enum`) and emits `AxonRegistry` plus
    `declare module "axon-gui" { interface AxonControllers … }`. In VS Code, `Axon.Greeter.greet(` completes names
    and types while you write the frontend.
  - **Frontend controllers → Python**: uses the TypeScript compiler API to read
    `AxonController.register("DocsJS", { … })` (object literals, factory functions and class instances) and emits
    `Protocol`s plus a `connect(web_name)` entry point, so `api.DocsJS.mirror(` completes in Python. Without
    `typescript` installed it degrades to a regex pass (names only).
  - `axon-gui/vite-plugin`: regenerates on `vite dev` start and on save (~150 ms); `vite build` skips it so the build
    never depends on a Python environment.
  - `--check` compares instead of writing, for drift checks in CI.
- `AxonControllers` is a public typing seam: with no generated file, `Axon` stays `any` — same behaviour as before.

### Notes

- The generator ships **in the same repo** as the framework: it depends on both sides' type contracts (the TS module
  augmentation point and the Python registry semantics). Splitting it out would create a generator/framework/client
  version matrix whose failure mode is "autocomplete looks wrong", which is worse than having none.
- All three official templates (Vue / React / Angular) ship `npm run types` and `types:check`; the Vue and React
  templates also wire the Vite plugin for automatic regeneration.

## [5.4.7] - 2026-11-26

### Improved

- **Type quality**: the whole package is now `mypy --strict` clean (was 164 errors), and ships
  `py.typed` (PEP 561) — your own mypy/pyright run actually checks our annotations.
- Return types filled in across the public API: `AxonFuture[T]`, `AxonCall.*`, `AxonCross.*`,
  `AxonStore.*`, `AxonEvent.*`; `AxonPYCall.cancel()` is now a real `AxonFuture.cancel()`
  (no more monkey-patched method on a `Future` instance).
- Split `AxonController.get_attr()` out: reading an attribute (which may not be callable) is separate
  from getting a callable; `get_prop()` now raises a clear error when the attribute is not a function.

### Fixed

- **`AxonGUI.showEvent` was defined twice** (first registering the window, then dispatching the `show`
  event), so the second definition silently replaced the first — a window that was closed and shown again
  never got re-registered in `AxonGUI.instance_dict`, and cross-window calls reported "web not found".
  Both actions now happen in one override.
- `acceptNavigationRequest` accepts `QUrl | str`; `createWindow`'s return type matches the Qt 6 signature.

## [5.4.5] - 2026-11-25

### Changed (breaking)

- `AxonAsset.register()` → **`AxonAsset.from_bytes()`**, `AxonAsset.register_file()` → **`AxonAsset.from_file()`**;
  the module-level aliases are now `asset_url()` / `asset_url_from_file()`. The old names are gone
  (only 5.4.4 ever used them) — `register` collided with "register an object on a window"
  (`AxonController.register`) and described the mechanism rather than the purpose.

### Improved

- **Automatic asset lifetime**: bytes from `from_bytes()` need no manual housekeeping — assets idle for
  10 minutes are dropped, and past 256 MB of bytes the least-recently-used are evicted
  (`AxonAsset.configure(ttl=..., budget=...)` or `AXON_ASSET_TTL` / `AXON_ASSET_BUDGET_MB`);
  `release()` stays for "free it right now". File-backed assets don't count toward the budget.
- `from_file()` no longer reads the file into memory: the scheme handler opens it with `QFile` per
  request and streams it to Chromium, so multi-hundred-MB videos or installers are fine
  (the URL returns 404 once the file is moved or deleted).

## [5.4.4] - 2026-11-25

### Added

- **Binary / large files over an `axon://` URL**: `AxonAsset.register(bytes, name=...)` and
  `AxonAsset.register_file(path)` turn bytes into `axon://asset/<token>/<filename>`, which you can
  hand straight to `<img src>`, `<video src>`, `fetch()` or `<a download>` — the payload never goes
  through QWebChannel and is never base64-encoded. Measured: 1 MB in 3 ms, 2 MB in 83 ms.
  - The scheme is registered as `SecureScheme | CorsEnabled | LocalAccessAllowed | FetchApiAllowed`
    and replies with `Access-Control-Allow-Origin: *`, so `fetch()` works from a local page.
  - Lifetime: `AxonAsset.release(url)` / `clear()` / `count()`; unreleased assets live until exit.
  - Limitation: `QWebEngineUrlRequestJob` exposes no request headers, so **no Range support**
    (video seeking and resumable downloads are unavailable).

## [5.4.3] - 2026-11-25

### Added

- **Automatic compression for large strings**: strings ≥256KB are gzip+base64 encoded on the wire
  (only when it actually shrinks). At 16MB this takes a transfer from 1.25–1.68s down to ~0.42–0.46s.
  No API change; enabled only when both sides advertise support (old peers keep the plain string).

## [5.4.2] - 2026-11-25

### Performance

- Request coalescing: calls made in the same JS tick go out as one message.
- Reply batching: worker results are flushed once per event-loop turn.
- No API change: every call still settles on its own; timeouts and errors behave the same. Numbers in `core-py/benchmarks/README.md`.

## [5.4.1] - 2026-11-25

### Added

- **External links go to the system browser**: `AxonGUI` now intercepts http(s) links (including
  `target="_blank"`) and opens them with `QDesktopServices.openUrl` instead of navigating the app away.
  Loopback hosts (`127.0.0.1` / `localhost` / `::1`) are unaffected.
  - Disable: `AxonGUI(..., options={"open_links_externally": False})`
  - Keep extra hosts in-app: `options={"external_allow_hosts": ["my.backend"]}`
  - `mailto:` / `tel:` are handled too.

## [5.4.0] - 2026-11-25

### Changed (breaking)

- **Repo split**: the docs site and the project templates moved out. This repo is now just the runtime + CLI.
  - Docs → [AxonGUI/axongui.github.io](https://github.com/AxonGUI/axongui.github.io) (<https://axongui.github.io/>), consuming `axon-gui` from npm.
  - Templates → [AxonGUI/templates](https://github.com/AxonGUI/templates), one directory per framework.
  - `docs/` and `template/` are gone; old `https://axongui.github.io/Axon/*` links redirect.

### Added

- **`axon-gui init --template`** with Vue 3 / React 19 / Angular 20, plus `--list`. `--shell` is now an overlay
  (copies `main.py` and `web/index.html`) instead of string surgery, so adding templates needs no core changes.

### Fixed

- **npm typings**: `vite-plugin-dts` `rollupTypes` put internal types into `declare module "./AxonChannel"`,
  so `IAxonChannels` / `AxonJSCallHandler` / `AxonPYCall` were unresolvable for consumers with
  `skipLibCheck: false`. Now emits one `.d.ts` per source file (npm `1.1.1`).
- **Custom event names**: `AxonEvent.addListener("my:event", fn)` used to fail with
  `not assignable to keyof AxonEventMap`; built-ins keep their mapped types, custom names fall back to `(...args) => any` (npm `1.1.2`).

## [5.3.6] - 2026-11-25

### Added

- **Cross-window interaction (`AxonCross`)**: with several windows open, they can call each
  other, broadcast, and emit events.
  - JS: `AxonCross.windows()` / `has(web)` / `web(name)` /
    `call({web, controller, func, args, kwargs, timeout})` / `broadcast({...})` /
    `emit(type, ...args)` / `emitTo(web, type, ...args)`.
  - Python: `AxonCross.windows()` / `has()` / `call()` / `broadcast()` / `results()` /
    `emit()` / `emit_to()`.
  - Every cross-window call is routed through Python (the only side that knows which windows
    are alive); broadcast isolates errors per window and returns `{web, ok, value?/error?}`;
    `A → B → A` round-trips do not deadlock.
- `AxonPYCall.call/broadcast` accept `timeout` (milliseconds) and raise `TimeoutError`
  instead of hanging.

### Fixed

- Closed windows are removed from `AxonGUI.instance_dict` (previously the dict only grew, so
  cross-window calls could hit a dead page); calling a closed window now fails fast with
  `web 'x' not found`, and `show()` re-registers it.
- Writing to a shared Store from JS now reaches the other windows: `store.set()` goes through
  Python's `set` (which fans out), instead of only updating the local cache.

### Docs

- New "Cross-window interaction" page (`/examples/multi-window`, `/en/examples/multi-window`) plus
  `AxonCross` on both API pages.


## [5.4.6] - 2026-11-25

### Fixed

- `axon-gui init --shell` did not work for templates whose entry HTML is not `web/index.html` (Angular uses
  `web/src/index.html`). The entry path is now declared by `web.index` in `template.json`. All three templates verified.


### Docs

- Sidebar reshuffle: a new "Example projects" group at the end holds [this docs site](/en/projects/docs-site)
  and "Dual mode"; dual mode moved out of "Getting started" (it is an `if` you write on `AxonInit()`'s
  status, not a framework capability).
- "Cross-window interaction" moved into "Live examples"; the example now deliberately uses different
  names for the controller (`Series`) and the window (`charts`).
- "Events" is split by direction: **JS fires → Python listens** and **Python fires → JS listens**,
  never mixed in one block.
- Table first columns get a minimum width so long code columns cannot squeeze them one character per line.

### Changed

- **axon-shell 0.2.0 keeps only the native layer**: the title bar, menu bar, window-button styling and themes are gone, and the package no longer ships `shell.css`. It provides a frameless window, drag-region hit testing, window control, window-state events and a native menu bridge. The two "draw your own title bar" docs pages were rewritten to match.
- Window chrome moved to its own repository, [AxonGUI/AxonShell](https://github.com/AxonGUI/AxonShell): `AxonWindow` and `examples/shell` are no longer part of the core repo.
- JS call sites: `fn([args], kwargs, timeout)` is only treated as the packed form when the first argument is an array **and** more arguments follow; `fn([{...}])` now means "pass one array argument".

### Added

- **Bilingual documentation**: the docs site now uses VitePress `locales` (Simplified Chinese at
  the root, English under `/en/`) with a switcher in the top-right corner. Both languages share one
  component set and one build; example ids match one to one. A new `theme/i18n.ts` provides the
  zh/en strings for buttons, the status bar and message-flow titles.

### Changed

- `docs/verify_docs.py` now drives two English example pages as well (22 examples), and
  `docs/verify_offline.py` checks one page per language by default (12 assertions).

## [5.3.5] - 2026-11-25

### Added

- `axon-gui init <name> --shell`: generate the frameless variant directly — installs `axon-shell`,
  swaps `main.py` to `AxonShellWindow`, and ships a `data-axon-drag` title bar with `min`/`max`/`close`
  buttons. The default template is unchanged (native OS title bar).
- The template's static server also exposes `/axon-shell/shell.js` from an installed `axon-shell`
  package, so a page can always `<script src="/axon-shell/shell.js">`.

## [5.3.4] - 2026-11-23

### Fixed

- **A packaged windowed client showed a blank page**: with `sys.stderr` set to `None`, the static
  server's `log_message()` raised `AttributeError` on every request, so every connection was
  dropped (`ERR_EMPTY_RESPONSE`). Logging now guards for the missing stream and a failing request
  returns 500 instead of dropping the connection. CI's offscreen smoke test had hidden this class
  of bug — packaging changes must be run on a real desktop from now on.
- **The client window was enormous / off-screen**: it is now clamped to 94% of
  `availableGeometry()` and centred, instead of a hard-coded `1280×840`.
- **Slow first start**: the client now defaults to `--onedir` and no longer unpacks 200+ MB on
  every launch.

### Changed

- The client artifact is now a directory (`AxonDocs/AxonDocs.exe`); the Release zips the whole
  directory.
- `axon-gui init` fetches the template from the tag **matching the installed package version** and
  only falls back to `main` when that tag is missing, so the CLI and the template cannot drift
  apart.

## [5.3.3] - 2026-11-23

### Added

- One project icon: master `assets/axon-mark.svg` (the A plus the channel in the middle).
  `tools/make_icons.py` generates the 16–256 PNGs, `axon.ico` and the 512 avatar in one run, and
  keeps the docs favicon, template logo and window icon in sync.

## [5.3.2] - 2026-11-23

### Fixed

- **A project generated by `axon-gui init` after `pip install` always failed `npm install`**
  (`TS2307`): the old implementation only vendored `core-js` and `core-py/axon` when running
  *inside* the repository. Both paths now behave the same, and a missing `dist/` falls back to the
  prebuilt artifact of the same version from npm.
- The generated project's `[tool.uv.sources]` key was still `axon`; it is now `axon-gui`.

### Changed

- `core-js/dist` is committed; a `dist/build-info.json` source fingerprint is committed next to it
  and CI only verifies that file (the member order of `index.d.ts` is not stable across
  environments, so a byte comparison would always fail).

## [5.3.1] - 2026-11-23

### Added

- Two modes for the docs site: a plain manual when no Python backend is present, and clickable
  examples with both sides' payloads when it is opened inside `AxonGUI`.
- The GitHub Pages docs site, multi-platform Release clients (Windows / Linux), the Python package
  and the npm package.
- The `axon-gui init` scaffold and `tools/make_icons.py`.
