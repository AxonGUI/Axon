# UI 线程与窗口壳（多宿主设计）

> 状态：设计稿 v0.2 · 2026-12-16
> 进度：S1、S2、S3 已合入（#105、#106；S3 在 axon-shell 0.5.0）；S4 已合入（pywebview 壳原语，6.0.15）；S5（Tauri）待做。
> 读者：框架维护者；不是用户文档。
> 关联：[host-protocol.md](host-protocol.md)、[language-matrix.md](language-matrix.md)

## 1. 问题

两处现有设施是「Qt 形状」而不是「宿主形状」：

| 设施 | 现状 | 问题 |
| --- | --- | --- |
| `AxonMagicGUI` | `QObject` + `runSignal`，把可调用对象投递到 Qt 主线程 | 没有 Qt 事件循环就不能工作；名字、单例、`Future` 语义都绑在 Qt 上 |
| `AxonShellWindow` | 直接继承 `AxonGUI`（`QMainWindow`），~500 行 Qt 代码；`WindowBridge` 是 `QObject` + `Slot` | 壳与 Qt 焊死；换宿主等于重写壳 |

目标：**同一套语义在 Qt / pywebview / Tauri / C++ 宿主成立**；JS 侧 API 不变；Python 应用代码不出现 `QWidget`。

## 2. 分层

```
应用
 └ axon-shell     壳的糖：无边框窗口 + 拖动区 + 窗口控制 + 菜单/托盘 + 前端皮肤
     └ AxonHost   壳原语 + UI 线程投递（宿主契约，见 host-protocol.md）
         └ 宿主实现：QtHost / PyWebviewHost / TauriBackend / C++Host
```

- 壳包（`axon-shell`）不 import PySide6；Qt 专属实现（`QMenu` 弹出、`QSystemTrayIcon`、Windows `WM_NCHITTEST`）放进宿主的壳插件。
- 皮肤（`assets/titlebar.js` / `titlebar.css`）与 JS API 不变：`Axon.Window.minimize()` 仍然是控制器方法。

## 3. UI 线程投递

### 3.1 契约

```python
host.run_on_ui(func, *args, **kwargs) -> concurrent.futures.Future
```

| 情形 | 行为 |
| --- | --- |
| 在 UI 线程调用 | **同步内联执行**，返回已完成的 `Future`；异常放进 Future，不向调用方抛 |
| 在其他线程调用 | 入队到宿主事件循环，返回 Pending Future；执行完成时 resolve |
| 宿主没有事件循环 / 已关闭 | 抛 `AxonNotConnectedError`（具名错误，不静默） |
| 多个线程同时投递 | 保持各自线程的入队顺序（Qt queued connection / `call_soon_threadsafe` 均为 FIFO） |
| 取消 | 不支持：`future.cancel()` 返回 `False` |

「UI 线程」定义：宿主事件循环所在线程。Qt 是 `QCoreApplication.instance().thread()`；asyncio 是 `loop` 创建线程。

### 3.2 公开 API

```python
from axon import ui_call

future = ui_call(do_stuff, 1, x=2)   # 任意线程
future.result(timeout=5)
```

- `ui_call` 取「当前活跃宿主」的 `run_on_ui`；没有活跃宿主时抛 `AxonNotConnectedError`。
- 过渡期兼容：`PySide6` 可导入但应用没建宿主时，`ui_call` 回退到 Qt 单例投递（与 `AxonMagicGUI` 同一实现），保证旧应用不改代码。
- `AxonMagicGUI` 保留，且与 `ui_call` 共用同一条投递路径（Qt 宿主上 `ui_call` 最终走 `AxonMagicGUI.run`）；新代码不再需要 `AxonMagicGUI()`。

### 3.3 宿主实现

- **Qt**：`QtHost.run_on_ui` 判断当前线程是否为主线程；是→内联，否→`AxonMagicGUI` 的 `runSignal`（queued）。`QtHost` 构造时登记为活跃宿主。
- **pywebview**：GTK 用 `GLib.idle_add`、WinForms 用 `native.BeginInvoke`（Cocoa 没有投递入口，跨线程调用抛 `AxonNotConnectedError`）；UI 线程判定 `threading.current_thread() is self._ui_thread`（`start()` 时记）；未 `start` 时内联执行。
- **Tauri/C++**：内核自己的事件循环投递（Rust：`tao` 事件代理；C++：`QMetaObject::invokeMethod(Qt::QueuedConnection)` 或等价）。

### 3.4 不做什么

- 不把「UI 线程」概念暴露成新线程模型：应用仍只有一个主线程，`ui_call` 只解决「从工作线程回到 UI 线程」。
- 不做跨宿主线程池：投递语义由宿主决定，套件只断言「执行线程 == UI 线程」「顺序」「异常传播」。

## 4. 窗口壳

### 4.1 壳原语（AxonHost 增量）

| 原语 | 语义 | caps |
| --- | --- | --- |
| `open_window(name, url, options)` | `options.frameless` / `transparent` / `resizable` | `window.frameless` |
| `window_control(name, op, **kw)` | `minimize` / `maximize` / `restore` / `close` / `fullscreen` / `flash` / `set_opacity` / `always_on_top` / `skip_taskbar` / `set_title` / `set_min_size` / `set_max_size` / `set_resizable` / `show` / `hide` / `activate` / `center` / `set_bounds` / `move_to` / `resize_to` / `move_by` / `close_guard` / `confirm_close` / `begin_system_move` / `system_menu` | `window.control` |
| `window_state(name)` | `{visible, minimized, maximized, fullscreen, focused, alwaysOnTop, resizable, x, y, width, height}`（不可读的字段为 `None`） | `window.control` |
| `screens()` | `[{x, y, width, height, scale, primary, workX?, workY?, workWidth?, workHeight?}]` | `window.screens` |
| `set_drag_regions(name, regions)` | 页面上报可拖拽矩形（`{x, y, w, h}`），Qt 宿主用 `WM_NCHITTEST` 命中 | `window.drag` |
| `popup_menu(name, spec, request_id)` / `close_menu(name)` | 原生右键/系统菜单，选中项以 `windowMenu` 事件回传 | `window.menu` |
| `tray_set(icon, menu)` / `tray_remove()` | 托盘图标与菜单 | `tray`（Tauri 宿主已实现并条件声明；Qt/pywebview 暂不实现） |

宿主事件（`host.on(event, cb)`）：`windowState`（状态变化，60ms 合并）、`windowCloseRequested`（关闭守卫拦截了这次关闭）、`windowMenu`（菜单项被选中）、`windowClosed`（窗口关闭）。

不支持的原语：**抛具名错误**（`AxonCapabilityError`，`host-protocol.md` §5 规则），不静默降级。

### 4.2 壳 API（axon-shell 0.5）

```python
from axon_shell import ShellWindow

win = ShellWindow(host, "main", "http://127.0.0.1:5173", title="Demo",
                  min_size=(760, 520), size=(1280, 840))
```

- `ShellWindow(host, web_name, url, ...)`：纯 Python，只有 `host` 一个依赖；内部把 `Axon.Window.*` 控制器注册成普通控制器（`host.register_controller`），方法体直接调 `host.window_control` / `window_state`。Qt 与 pywebview 宿主的壳原语齐全（pywebview 6.0.15 起：几何/状态/控制、关闭守卫与 `windowState` / `windowCloseRequested` / `windowClosed` 事件；`window.drag` / `window.menu` / `tray` 不声明，壳用 `enableFallback` 手动拖窗）。
- `AxonShellWindow(web_name, url, ...)`：Qt 兼容入口（`host` 只能是 PySide6 宿主），仍支持「不传 host 直接建窗口」的旧用法；非 Qt 宿主传进来会 `TypeError` 指向 `ShellWindow`。
- `WindowBridge` 不再作为公开类导出；`axon_shell.__getattr__` 保留一个版本的 shim，导入即给出 `DeprecationWarning` 指向 `WindowController`。
- 前端皮肤一行不改：`shell.js` 调的仍是 `Axon.Window.minimize()` 等控制器方法。

### 4.3 平台差异（只进 caps，不进 API 形状）

| 差异 | 处理 |
| --- | --- |
| Windows 原生缩放边框（`WM_NCHITTEST`） | Qt/C++ 宿主实现为 `window.nativeResize`；pywebview/Tauri 用 JS 拖边或宿主 API，caps 声明 |
| macOS 无边框与交通灯 | 宿主负责；壳不假设按钮位置 |
| 托盘 | Qt/pywebview 不声明 `tray`；Tauri 在托盘真正创建成功时声明 `tray`；壳在 caps 缺失时抛 `AxonCapabilityError`，不静默降级 |
| 系统菜单 | Windows/Linux 有，macOS 无原生系统菜单 → `window.menu` 按平台细分 |

手感不承诺一致（拖动、缩放曲线、动画），**状态语义承诺一致**：`window_state` 的字段与事件时序在所有宿主相同。

### 4.4 验收

每个宿主跑同一组壳断言（套件新增 `shell/*`）：

1. `minimize`→`window_state.visible` 不变、`focused=false`；`restore` 回来；
2. `maximize`→`maximized=true`；`restore`→false；
3. `close`→`windows()` 不含该窗口、`windowClosed` 事件到达；
4. 拖动区点击不触发按钮（前端断言 `titlebar` 按钮不响应拖拽坐标）；
5. `set_drag_regions` 改区后旧区不再可拖；
6. 不支持的 caps：调用抛 `AxonCapabilityError`，且套件把它记为「不适用」而不是失败。

## 5. 实施顺序

| 步 | 内容 | 验收 |
| --- | --- | --- |
| S1 | `host.run_on_ui` + `ui_call`；`AxonMagicGUI.run` 委托 | 旧应用不改代码；新增「非 UI 线程投递到 UI 线程」断言 |
| S2 | 壳原语进 `AxonHost` + `QtHost` | Qt 上壳断言 6/6，行为与现状一致 |
| S3 | `axon-shell` 0.5：`ShellWindow` 纯 Python + `AxonShellWindow` 兼容 | 已合入（0.5.0，2026-12-16）；壳断言 9 条；`WindowBridge` 退出公开面 |
| S4 | pywebview 宿主实现壳原语 | 已合入（6.0.15）：`AxonShell/tests/verify_pywebview.py` 29 条（状态/控制/置顶/关闭守卫/事件，`window.drag`/`window.menu`/`tray` 按 caps 断言不支持）；`sync=false` 文档 |
| S5 | Tauri 宿主 | 壳断言 + 崩溃/load/scheme |

## 6. 风险

1. **拖动/缩放的手感差异大**：只承诺状态语义，手感进 caps；文档不写「体验一致」。
2. **壳 0.5 是破坏性内部重构**：`WindowBridge` 撤出公开面；中英 README/CHANGELOG 要写清迁移。
3. **托盘缺失的宿主**：应用必须能在没有托盘的环境运行（caps 检查 + 文档）。
4. **ui_call 的过渡回退**（无宿主时回退 Qt）是临时缝：第二个宿主落地后删除，避免语义分叉。
