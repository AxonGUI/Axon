<p align="center">
  <img src="assets/axon-mark.svg" alt="Axon" width="88" height="88" />
</p>

<p align="center"><a href="README.md">简体中文</a> · <b>English</b></p>

# Axon (package name `axon-gui`)

[![PyPI](https://img.shields.io/badge/PyPI-axon--gui%207.1.0-3451b2)](https://pypi.org/project/axon-gui/)
[![npm](https://img.shields.io/badge/npm-axon--gui%203.1.0-cb3837)](https://www.npmjs.com/package/axon-gui)
[![docs](https://img.shields.io/badge/docs-GitHub%20Pages-3451b2)](https://axongui.github.io/en/)
[![release](https://img.shields.io/badge/download-Windows%20%7C%20Linux-2ea44f)](https://github.com/AxonGUI/Axon/releases)

A hybrid desktop framework: write the backend in host code (Python / Rust / Go), the interface in HTML/CSS/JS.
Your logic runs in a host process (Python with PySide6 or pywebview, Rust with Tauri 2, Go with MyGo), the web page runs in its WebView;
objects on both sides are exposed to each other as syntactic sugar, so each side calls the other like a local object.

```python
# Host (Python): call the frontend
Axon("main").UserCard.render({"name": "Ada"})     # JS: UserCard.render(...)
await Axon("main").UserCard.theme                 # read a JS property

# Frontend: call the host
await Axon.Users.add("Ada", 36)                   # a method of @AxonController("main")
await Axon.Users.count                            # read a host property
await Axon.Users.add(["Ada", 36])                 # packed form, for kwargs / timeout
```

- Hosts: PySide6 6.7 – 6.x (Qt WebEngine, < 7.0) / pywebview 6.2+ (system WebView) / Tauri 2 (Rust host, system WebView) / MyGo (Go host, system WebView) + any frontend (templates use Vue 3 + Vite)
- Python: 3.12 / 3.13 / 3.14 / 3.15 (metadata `>=3.12,<3.16`, matching the wheels PySide6 publishes); Rust host: `hosts/rust/tauri` + `sdk/rust`, stable toolchain; Go host: `hosts/go/mygo`, Go 1.27+ (a MyGo requirement)
- License: MIT

## Documentation (Chinese / English)

Hosted on GitHub Pages: Chinese **<https://axongui.github.io/>** · English **<https://axongui.github.io/en/>**
(use the globe icon in the top-right corner to switch; both languages share one component set and one build)

The same site has two modes — you do not need two sites:

- **open it in a normal browser** -> a plain manual, code only;
- **open it in the docs desktop client** -> the buttons really call the host backend and the
  message flow between the two sides is listed step by step.

## Download

Every [release](https://github.com/AxonGUI/Axon/releases) ships two kinds of artifacts:

| Artifact | What it is |
| --- | --- |
| `axon_gui-*.whl` / `axon_gui-*.tar.gz` | the Python package: `pip install axon_gui-*.whl` |
| `axon-gui-*.tgz` | the frontend package: `npm i ./axon-gui-*.tgz` |

The docs desktop client (`AxonDocs`, with a bundled Python runtime) follows the docs repository:
[AxonGUI/axongui.github.io Releases](https://github.com/AxonGUI/axongui.github.io/releases).

## Related projects

| Repository | What it is |
| --- | --- |
| [AxonGUI/Axon](https://github.com/AxonGUI/Axon) | The framework itself: channels, controllers, events, store, sugar |
| [AxonGUI/AxonShell](https://github.com/AxonGUI/AxonShell) | Optional window chrome (`pip install axon-shell`): frameless window, drag/resize hit-testing, window controls, native menus |
| [AxonGUI/templates](https://github.com/AxonGUI/templates) | 13 project templates (PySide6 / pywebview / Tauri 2 / MyGo × Vue 3 / React 19 / Angular 22, plus pywebview-vanilla); `axon-gui init` takes the 7 Python-host ones, the 3 Tauri and 3 MyGo ones are cloned from the repo |
| [AxonGUI/axongui.github.io](https://github.com/AxonGUI/axongui.github.io) | Documentation site (with live examples and the desktop client build) |

The chrome lives in its own package because "what the window looks like" is not "how the channel works". Install `axon-shell` if you want the drawn title bar; skip it if you only want the bridge.

## Repository layout

| Path | Contents |
| --- | --- |
| `hosts/python/axon/` | Python runtime (distribution root): `Axon` (the call-JS sugar), `AxonController` (register Python controllers), `AxonStore`, `AxonEvent`, host-neutral kernel |
| `hosts/python/axon/hosts/pyside6/` | PySide6 host (Qt WebEngine): `AxonGUI`, `AxonGUIOptions`, `AxonMagicGUI`, `Pyside6Host` |
| `hosts/python/axon/hosts/pywebview/` | pywebview host (system WebView): `PyWebviewHost` |
| `hosts/rust/tauri/` + `sdk/rust/` | Rust host (Tauri 2) and Rust controller SDK (`axon-controller`, `axon-tauri-host`, …) |
| `hosts/go/mygo/` + `sdk/go/` | MyGo host (Go, with the `Host` kernel) and Go controller SDK (including the `Host` interface) |
| `core-js/lib/` | Frontend runtime: `AxonInit`, `Axon` (the Proxy that calls the host), `AxonController`, `AxonStore`, `AxonEvent` |
| `assets/` | icons: master `axon-mark.svg` (the A plus the channel in the middle), glyph-only `axon-mark-glyph.svg`, the traced legacy icon `axon-mark-legacy.svg`; `tools/make_icons.py` generates the PNGs / `axon.ico` / the org avatar from the master, so the site favicon, the exe icon, the window icon and the template logo all come from one file |
| `tools/make_icons.py` | change the icon by editing the master, then run this once |
| `hosts/python/axon/cli.py` | `axon-gui init`: fetch a template from the templates repo and vendor the runtime into the project |
| `docs/design/` | multi-host design: host contract, transport contract, language × side matrix (paired with `spec/controller.md`) |

## Quickstart

Two routes for users; both are spelled out in [Quickstart](https://axongui.github.io/en/guide/quickstart):

```bash
# Route 1: generate a project from the official template (recommended)
#   install the command first, globally available: uv tool / pipx / pip install --user
uv tool install axon-gui
axon-gui init myapp && cd myapp
uv sync && ( cd web && npm install && npm run build && cd .. )
python main.py

# Route 2: install the packages (pick the host extra; the base package no longer pulls Qt)
pip install "axon-gui[qt]"        # Qt host (PySide6)
pip install "axon-gui[webview]"   # system WebView host (pywebview)
npm install axon-gui
```

To hack on this repository itself:

```bash
sudo apt-get install -y libxkbfile1      # QtWebEngine needs it on Linux
cd hosts/python && uv sync --extra qt --extra dev && cd ../..   # Python 3.12 + PySide6 + dev
cd core-js && npm ci && npm run build && cd ..   # frontend runtime -> dist/
```

## Verification

This is not "written and never run": the automation uses the real dependencies, a real
window and the real channel.

```bash
hosts/python/.venv/bin/python hosts/python/tests/run_web_tests.py           # 76 interface assertions (real WebEngine; 74 on the pywebview host)
hosts/python/.venv/bin/python hosts/python/tests/run_multi_window_tests.py  # 37 cross-window assertions (two real windows)
```

Each native host has its own verifier: the Rust host (`hosts/rust/tauri`) and the Go host (`hosts/go/mygo`) run their Linux / Windows / macOS smoke and 53-check verifier in CI.

Templates and docs have their own verification: the templates repo runs `tools/verify_template.py`
(real window, clicking buttons), the docs repo runs `scripts/verify_docs.py` / `verify_offline.py`.

Latest run: `76/76` interface assertions (PySide6 host), `74/74` (pywebview host), `37/37` cross-window
assertions, all 10 templates built and contract-tested.

## Status

A personal project, the API still moves: the core channels (calls / properties / events / store /
main thread) work end to end, Linux / Windows / macOS (arm64 + Intel) all have regression scripts,
and macOS also runs a real-window visibility check in CI. A crashed renderer or a mid-flight channel
loss has defined behaviour (`AxonChannelLostError` + `renderProcessCrashed` + automatic reload) instead
of leaving a call hanging forever. `pip install "axon-gui[qt]"` resolves from PyPI (7.1.0) and
`axon-gui@3.1.0` is on npm; all four hosts expose the same message semantics to the web page —
differences are in the [host capability matrix](https://axongui.github.io/en/guide/hosts).
Good as an architecture reference or as source you read and adapt; not something to put into
production as a dependency yet.

---

Contributing and security: [Contributing](CONTRIBUTING.en.md) · [Security](SECURITY.en.md) · [Changelog](CHANGELOG.en.md)
（中文：[参与开发](CONTRIBUTING.md) · [安全策略](SECURITY.md) · [变更记录](CHANGELOG.md)）
