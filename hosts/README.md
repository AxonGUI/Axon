# 宿主适配（host adapters）

一个宿主 = 「窗口 + 事件循环 + JS 通道」的实现。框架语义（控制器、Proxy、
codec、事件、跨窗口）与宿主无关，宿主只决定**窗口能力**，并把前端与内核接上。

## 目录规则

新增一个宿主框架时，在**三类位置各放一处**（语言决定位置，框架决定子目录）：

| 语言 | 位置 | 例子 |
| --- | --- | --- |
| Python（适配层） | `core-py/axon/hosts/<框架>/` | `qt/`、`pywebview/` |
| 前端传输 | `core-js/lib/hosts/<框架>.ts` | `qt.ts`、`pywebview.ts`、`tauri.ts` |
| 原生宿主 | `hosts/<语言>/<框架>/` | `hosts/rust/tauri/` |

Python 适配必须在包内（`axon.hosts.pyside6` 是公开导入路径），所以它不在本目录；
本目录只放**非 Python** 的宿主实现。`hosts/README.md` 是索引，别只改一个地方。

## 现状

| 宿主 | Python 适配 | 前端传输 | 原生宿主 | 能力（caps） |
| --- | --- | --- | --- | --- |
| Qt（PySide6） | `core-py/axon/hosts/pyside6/` | `core-js/lib/hosts/pyside6.ts` | —（随 PySide6 轮子） | `window.multi` `window.control` `window.screens` `scheme.range` `renderCrash` |
| pywebview | `core-py/axon/hosts/pywebview/` | `core-js/lib/hosts/pywebview.ts` | — | `window.control` `window.multi` `window.screens` `window.frameless` |
| Tauri 2 | —（宿主在 Rust 侧） | `core-js/lib/hosts/tauri.ts` | `hosts/rust/tauri/` | `codec` `window.control`（托盘可用时 `+tray`） |

控制器 SDK（与宿主解耦，任意语言可当控制器）：`sdk/node`、`sdk/go`、`sdk/dotnet`、`sdk/rust`。

## 加一个宿主

见 [`spec/adding-a-host.md`](../spec/adding-a-host.md)。核心纪律只有两条：

1. **caps 只声明真能用的**——声明了但没实现的能力，契约测试与文档都救不了你；
2. 新宿主必须进 `core-py/tests/run_host_caps_tests.py` 的 `EXPECTED`，并把
   `AxonDocs/web/guide/hosts.md`（中英）的矩阵补上。
