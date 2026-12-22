# 宿主适配（host adapters）

一个宿主 = 「窗口 + 事件循环 + JS 通道」的实现。框架语义（控制器、Proxy、
codec、事件、跨窗口）与宿主无关，宿主只决定**窗口能力**，并把前端与内核接上。

## 目录规则

新增一个宿主框架时，在**三类位置各放一处**（语言决定位置，框架决定子目录）：

| 语言 | 位置 | 例子 |
| --- | --- | --- |
| Python（适配层） | `hosts/python/axon/hosts/<框架>/` | `pyside6/`、`pywebview/` |
| 前端传输 | `core-js/lib/hosts/<框架>.ts` | `qt.ts`、`pywebview.ts`、`tauri.ts`、`mygo.ts` |
| 原生宿主 | `hosts/<语言>/<框架>/` | `hosts/rust/tauri/`、`hosts/go/mygo/` |

宿主实现按语言分目录：`hosts/python/`（Python 运行时分发包根，源码在 `hosts/python/axon/`）、
`hosts/rust/<框架>/` 与 `hosts/go/<框架>/` 并列。
Python 宿主以 `axon.hosts.<框架>` 为公开导入路径；Qt 专属入口 `AxonGUI` / `AxonMagicGUI`
从 `axon.hosts.pyside6` 导入（7.0.0 起不再从 `axon` 顶层导出）。
`hosts/README.md` 是索引，别只改一个地方。

类型检查：`tools/typecheck_hosts.py` 把 `hosts/python/axon` 拷进临时树，按真实模块路径
跑同一套 `mypy --strict` 参数（CI 的类型检查步骤就是它）；`axon/` 其余部分另由 pyright
查未用导入/函数。

## 现状

| 宿主 | Python 适配 | 前端传输 | 原生宿主 | 能力（caps） |
| --- | --- | --- | --- | --- |
| Qt（PySide6） | `hosts/python/axon/hosts/pyside6/` | `core-js/lib/hosts/pyside6.ts` | —（随 PySide6 轮子） | `asset` `codec` `window.multi` `window.control` `window.screens` `window.frameless` `window.drag` `window.menu` `scheme.range` `renderCrash` |
| pywebview | `hosts/python/axon/hosts/pywebview/` | `core-js/lib/hosts/pywebview.ts` | — | `asset` `codec` `window.control` `window.multi` `window.screens` `window.frameless` |
| Tauri 2 | —（宿主在 Rust 侧） | `core-js/lib/hosts/tauri.ts` | `hosts/rust/tauri/` | `asset` `scheme.range` `window.control`（`codec`、`window.screens` 可用时；托盘可用时 `+tray`） |
| MyGo（Go） | —（宿主在 Go 侧） | `core-js/lib/hosts/mygo.ts` | `hosts/go/mygo/` | `asset` `scheme.range` `window.control`（`codec` 默认开、`window.screens` 有显示器时） |

控制器 SDK（与宿主解耦，任意语言可当控制器）：`sdk/node`、`sdk/go`、`sdk/dotnet`、`sdk/rust`。

## 加一个宿主

见 [`spec/adding-a-host.md`](../spec/adding-a-host.md)。核心纪律只有两条：

1. **caps 只声明真能用的**——声明了但没实现的能力，契约测试与文档都救不了你；
2. Python 宿主必须进 `hosts/python/tests/run_host_caps_tests.py` 的 `EXPECTED`，并把
   `AxonDocs/web/guide/hosts.md`（中英）的矩阵补上；非 Python 宿主（Rust / Go）由自带验证台
   的 `__axonExpectedCaps` `need` / `forbid` 与三平台冒烟守住同一份矩阵。
