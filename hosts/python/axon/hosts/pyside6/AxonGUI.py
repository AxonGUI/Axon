from __future__ import annotations

import ctypes
import sys
from typing import Any, Optional, Sequence, TypedDict

from PySide6 import QtGui
from PySide6.QtCore import QEvent, QPoint, Qt, QTimer
from PySide6.QtWebEngineCore import QWebEnginePage

from ...AxonError import AxonNotConnectedError
from .AxonEngineView import AxonWebEngineView
from ...AxonEvent import AxonEvent
from ...AxonWindows import get_web as _registry_get_web
from ...AxonWindows import windows as _registry_windows
from ...AxonWindows import windows_dict as _registry_windows_dict

# need import to register controller
from ...AxonStore import AxonStoreBase, AxonStoreSyncManager  # noqa: F401  # pyright: ignore[reportUnusedImport]

WebName = str


class AxonGUIOptions(TypedDict, total=False):
    # 是否禁用 Qt 原生右鍵菜單 (設為 True 以支持前端自定義菜單)
    disable_native_context_menu: bool
    # 外链是否交给系统浏览器（默认 True：点 GitHub 链不会把窗口导航走）
    open_links_externally: bool
    # 额外视为「内部」的域名，例如自建后端
    external_allow_hosts: list[str]
    # 渲染进程崩溃后要不要自动重载: "reload"（默认）| "none"
    crash_recovery: str
    # 连续崩溃超过这么多次就不再重载（避免崩溃-重载死循环）
    crash_reload_limit: int
    # 无边框窗口：Qt 设 FramelessWindowHint，pywebview 走 frameless+easy_drag
    frameless: bool
    # 无边框窗口的「可缩放边框」像素宽度（Windows 原生命中测试用，默认 6）
    resize_border: int


# Win32 WM_NCHITTEST 的返回值（原生拖拽区/缩放边框）
HTTRANSPARENT = -1
HTCLIENT = 1
HTCAPTION = 2
HTLEFT = 10
HTRIGHT = 11
HTTOP = 12
HTTOPLEFT = 13
HTTOPRIGHT = 14
HTBOTTOM = 15
HTBOTTOMLEFT = 16
HTBOTTOMRIGHT = 17
WM_NCHITTEST = 0x0084

HOST_PLATFORM = (
    "win32" if sys.platform == "win32" else "darwin" if sys.platform == "darwin" else "linux"
)


# 已经关掉、等 Qt 在主线程销毁的窗口。
# 见 AxonGUI._retire：这里只是「别让 Python 回收得太早」，Qt 销毁后立刻清空。
_retired_windows: list[AxonGUI] = []


# noinspection DuplicatedCode,PyShadowingBuiltins
class AxonGUI(AxonWebEngineView):
    # 与宿主无关的窗口注册表共用同一个 dict（pywebview 等宿主也写这里）
    instance_dict: dict[WebName, AxonGUI] = _registry_windows_dict

    # 宿主能力表（前端通过 AxonEnv.caps / Axon.caps 读）。有活动宿主时取宿主的，
    # 否则退回 Qt 的能力集——AxonGUI 本身就是 Qt 引擎，这个默认不会误报。
    host_caps: frozenset[str] = frozenset()

    @staticmethod
    def get_web(web_name: WebName) -> AxonGUI | None:
        """按窗口名取当前活着的窗口（宿主无关注册表里的对象）。"""
        from typing import cast

        return cast("AxonGUI | None", _registry_get_web(web_name))

    @classmethod
    def windows(cls) -> list[WebName]:
        """还活着的所有窗口名（关掉的窗口会自动摘掉）。

        这是唯一的窗口枚举入口：``AxonGUI.windows()`` 与 ``AxonCross.windows()``
        内容一致。
        """
        return _registry_windows()

    def __init__(
        self, web_name: WebName, url: str, options: Optional[AxonGUIOptions] = None
    ) -> None:
        self.options = options or {}
        from ..host import get_active_host  # pyright: ignore

        _active = get_active_host()
        if _active is not None:
            self.host_caps = frozenset(_active.caps())
        else:
            from . import PYSIDE6_CAPS  # pyright: ignore

            self.host_caps = PYSIDE6_CAPS
        super().__init__(
            url,
            open_links_externally=self.options.get("open_links_externally", True),
            external_allow_hosts=self.options.get("external_allow_hosts", ()),
        )
        # 窗口壳（axon-shell）原语的状态：由宿主窗口自己记，壳不碰 Qt 对象
        self._resize_border = int(self.options.get("resize_border", 6))
        self._drag_regions: list[dict[str, float]] = []
        self._close_guard = False
        self._close_allowed = False
        self._resizable = True
        self._skip_taskbar = False
        self._min_size: tuple[int, int] = (0, 0)
        self._state_dirty = False
        self._menu_seq = 0
        self._active_menu: Any = None
        self._last_menu: Any = None  # 测试钩子（菜单对象）
        if self.options.get("frameless", False):
            self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        # UI 线程投递器：主线程创建，ui_call / AxonMagicGUI.run 共用
        from .magicgui import AxonMagicGUI  # pyright: ignore

        if AxonMagicGUI.instance is None:
            AxonMagicGUI()

        self.web_name = web_name
        # 实例字典
        self.instance_dict[web_name] = self
        # 内置channel注册
        from .AxonEnv import AxonEnv
        from ...AxonKernel import AxonController
        from .AxonJSCallHandler import AxonJSCallHandler
        from .AxonPYCallQt import AxonPYCall

        self.registerChannel("AxonEnv", AxonEnv(self))
        self.registerChannel("AxonJSCallHandler", AxonJSCallHandler())
        self.registerChannel("AxonPYCall", AxonPYCall())
        # 窗口关掉之后要从实例表里摘掉, 否则跨窗口调用会打到已经不存在的页面
        self.destroyed.connect(self._on_destroyed)
        # 自动注册controller
        AxonController.auto_register(self)
        # loadFinished 只有一个: 页面加载完成 + 前端通道就绪, 两件事都齐了才算数
        self._js_codec = False
        self._page_loaded = False
        self._js_ready = False
        self._load_finished_dispatched = False
        # 崩溃-重载计数: 连续崩到 crash_reload_limit 就停手，交给应用处理
        self._crash_count = 0
        self._load_generation = 0
        # 最近一次加载的结果: 加载失败时「页面已加载但通道迟迟不通」最难查，
        # 把 ok/url 记下来，配合 loadFailed 事件能直接看出卡在哪一步
        self.last_load: dict[str, object] | None = None
        self.loadStarted.connect(self._loadStarted)
        self.loadFinished.connect(self._loadFinished)

    def _on_destroyed(self, *_args: object) -> None:
        self._forget_window()

    def _forget_window(self) -> None:
        """把窗口从「现在有哪些窗口」里摘掉（再 show 会重新登记）。

        顺带把发给它的在飞调用了结掉：窗口关掉之后回包永远不会来，留着就是
        让调用方一直挂到超时（没写 timeout 就是永远）。等 ``destroyed`` 再做了结
        不够早——``deleteLater`` 排的销毁要等事件循环走到空闲，测试台用
        ``processEvents()`` 甚至根本不会处理 DeferredDelete。
        """
        if self.instance_dict.get(self.web_name) is self:
            self.instance_dict.pop(self.web_name, None)
            try:
                AxonEvent.dispatch_event("windowClosed", {"webName": self.web_name})
            except Exception:  # noqa: BLE001 - 监听器异常不影响关闭流程
                pass
        from ...AxonPYCall import fail_pending_for

        fail_pending_for(
            self.web_name,
            f"web `{self.web_name}` 已经关闭",
            AxonNotConnectedError,
        )

    def closeEvent(self, event: QtGui.QCloseEvent, /) -> None:  # noqa: N802 - Qt 命名
        if self._close_guard and not self._close_allowed:
            # 页面注册了关闭守卫（axon-shell 的 setCloseGuard）：先问一句再关，
            # 页面调 confirmClose()（confirm_close）才会真的关
            try:
                AxonEvent.dispatch_event("windowCloseRequested", {"webName": self.web_name})
            except Exception:  # noqa: BLE001 - 监听器异常不拦关闭流程
                pass
            event.ignore()
            return
        super().closeEvent(event)
        if event.isAccepted():
            self._forget_window()
            self._retire()

    def _retire(self) -> None:
        """把关掉的窗口交给 Qt，在主线程销毁。

        只靠 Python 的引用计数/GC 回收 ``QWebEngineView`` 是不可靠的：回收如果发生在
        工作线程（控制器线程池、asyncio 线程），``QWebEnginePage`` 的析构就在非 GUI
        线程上跑，Chromium 会直接 abort——

            Check failed: checker.CalledOnValidBrowserThread(thread_identifier).
            Must be called on Chrome_UIThread; actually called on Unknown Thread.

        这个崩溃在 Python 3.12/3.13 上偶发，3.14 上跑文档站的 68 项验证时稳定复现
        （3.14 改了循环 GC 的触发时机，同一段代码的回收时机跟着变）。

        做法：在 GUI 线程 ``deleteLater()``，同时把这个 Python 包装对象寄存到
        ``_retired_windows``——注册期间谁都不能回收它，等 Qt 真正销毁（``destroyed``
        信号在主线程发出）之后再放开引用。
        """
        if self in _retired_windows:
            return
        _retired_windows.append(self)
        self.destroyed.connect(self._release_retired)
        self.setParent(None)
        self.deleteLater()

    def _release_retired(self, *_args: object) -> None:
        try:
            _retired_windows.remove(self)
        except ValueError:
            pass

    def showEvent(self, event: QtGui.QShowEvent, /) -> None:  # noqa: N802 - Qt 命名
        # 关掉再 show 的窗口要重新登记, 否则跨窗口调用会说「web 不存在」
        self.instance_dict[self.web_name] = self
        AxonEvent.dispatch_js_event(self.web_name, "show")
        super().showEvent(event)
        self._schedule_state()

    def hideEvent(self, arg__1: QtGui.QHideEvent, /) -> None:
        self._schedule_state()
        AxonEvent.dispatch_js_event(self.web_name, "hide")
        super().hideEvent(arg__1)

    # ------------------------------------------------------------------ 窗口壳原语
    # axon-shell 的 Qt 宿主侧实现（无边框 / 拖拽区 / 关闭守卫 / 状态事件 / 原生菜单）。
    # 壳包本身不 import PySide6（见 docs/design/ui-thread-and-shell.md）。

    def set_drag_regions(self, regions: Sequence[dict[str, float]]) -> None:
        """网页上报的拖拽区（CSS 像素，窗口坐标系）。Windows 上供 WM_NCHITTEST 用。"""
        self._drag_regions = [
            {
                "x": float(r.get("x", 0)),
                "y": float(r.get("y", 0)),
                "w": float(r.get("w", 0)),
                "h": float(r.get("h", 0)),
            }
            for r in regions or ()
        ]

    def _hit_test(self, pos: QPoint) -> Optional[int]:
        """返回 WM_NCHITTEST 结果；None 表示交回 Qt 默认处理。"""
        if not self.rect().contains(pos):
            return None
        border = self._resize_border
        w, h = self.width(), self.height()
        x, y = pos.x(), pos.y()
        if border and not self.isMaximized() and not self.isFullScreen():
            on_left, on_right = x < border, x >= w - border
            on_top, on_bottom = y < border, y >= h - border
            if on_top and on_left:
                return HTTOPLEFT
            if on_top and on_right:
                return HTTOPRIGHT
            if on_bottom and on_left:
                return HTBOTTOMLEFT
            if on_bottom and on_right:
                return HTBOTTOMRIGHT
            if on_left:
                return HTLEFT
            if on_right:
                return HTRIGHT
            if on_top:
                return HTTOP
            if on_bottom:
                return HTBOTTOM
        for region in self._drag_regions:
            if (
                region["x"] <= x <= region["x"] + region["w"]
                and region["y"] <= y <= region["y"] + region["h"]
            ):
                return HTCAPTION
        return None

    def nativeEvent(self, eventType: Any, message: Any) -> Any:  # noqa: N802 (Qt 命名)
        if HOST_PLATFORM == "win32":
            try:
                if bytes(eventType) in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
                    from ctypes import wintypes

                    msg = wintypes.MSG.from_address(int(message))
                    if msg.message == WM_NCHITTEST:
                        x = ctypes.c_short(msg.lParam & 0xFFFF).value
                        y = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value
                        # WM_NCHITTEST 的坐标是物理像素；Qt 的 mapFromGlobal 要逻辑像素
                        dpr = self.devicePixelRatioF() or 1.0
                        logical = QPoint(int(x / dpr), int(y / dpr))
                        hit = self._hit_test(self.mapFromGlobal(logical))
                        if hit is not None:
                            return True, hit
            except Exception:  # noqa: BLE001 - 任何异常都不能影响窗口正常事件分发
                pass
        return super().nativeEvent(eventType, message)

    def set_close_guard(self, on: bool) -> None:
        """打开/关掉关闭守卫：打开后点关闭先发 windowCloseRequested 宿主事件。"""
        self._close_guard = bool(on)
        if not self._close_guard:
            self._close_allowed = False

    def confirm_close(self) -> None:
        """守卫放行后真的关闭窗口。"""
        self._close_allowed = True
        self.close()

    def host_window_state(self) -> dict[str, object]:
        """宿主视角的窗口状态（Pyside6Host.window_state 的读数）。"""
        geometry = self.geometry()
        return {
            "visible": self.isVisible(),
            "minimized": self.isMinimized(),
            "maximized": self.isMaximized(),
            "fullscreen": self.isFullScreen(),
            "focused": self.isActiveWindow(),
            "alwaysOnTop": bool(self.windowFlags() & Qt.WindowType.WindowStaysOnTopHint),
            "resizable": self._resizable,
            "x": geometry.x(),
            "y": geometry.y(),
            "width": geometry.width(),
            "height": geometry.height(),
        }

    # ------------------------------------------------------------------ 尺寸 / 外观 / 位置
    # 这些原来是 AxonShellWindow 自己管的 Qt 代码；壳改成宿主无关之后，它们归窗口层。

    def set_min_size(self, width: int, height: int) -> None:
        self._min_size = (max(0, int(width)), max(0, int(height)))
        self.setMinimumSize(*self._min_size)
        self._schedule_state()

    def set_max_size(self, width: int, height: int) -> None:
        """0 / 0 表示不限制。"""
        self.setMaximumSize(int(width) or 16777215, int(height) or 16777215)
        self._schedule_state()

    def set_resizable(self, on: bool) -> None:
        self._resizable = bool(on)
        if self._resizable:
            self.setMinimumSize(*self._min_size)
            self.setMaximumSize(16777215, 16777215)
        else:
            self.setFixedSize(self.size())
        self._schedule_state()

    def set_always_on_top(self, on: bool) -> None:
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, bool(on))
        if self.isVisible():
            self.show()
        self._schedule_state()

    def apply_skip_taskbar(self, skip: bool) -> None:
        """不占任务栏 / Alt-Tab（`Tool` 窗口）。"""
        self._skip_taskbar = bool(skip)
        flags = self.windowFlags()
        if self._skip_taskbar:
            flags |= Qt.WindowType.Tool
        else:
            flags &= ~Qt.WindowType.Tool
        visible = self.isVisible()
        self.setWindowFlags(flags)
        if visible:
            self.show()

    def flash(self, msec: int = 0) -> bool:
        """请求注意力（Windows 任务栏闪烁 / macOS 跳 Dock）。"""
        from PySide6.QtWidgets import QApplication

        QApplication.alert(self, max(0, int(msec)))
        return True

    def set_opacity_value(self, value: float) -> None:
        self.setWindowOpacity(min(1.0, max(0.1, float(value))))

    def set_bounds(self, x: int, y: int, width: int, height: int) -> None:
        self.setGeometry(int(x), int(y), max(1, int(width)), max(1, int(height)))

    def center_on_current_screen(self) -> None:
        screen = self.screen() or QtGui.QGuiApplication.primaryScreen()
        if screen is None:
            return
        area = screen.availableGeometry()
        geo = self.frameGeometry()
        self.move(
            area.x() + (area.width() - geo.width()) // 2,
            area.y() + (area.height() - geo.height()) // 2,
        )

    @staticmethod
    def screens_info() -> list[dict[str, Any]]:
        """屏幕列表：几何、工作区（扣掉任务栏）、缩放、是否主屏。"""
        primary = QtGui.QGuiApplication.primaryScreen()
        result: list[dict[str, Any]] = []
        for screen in QtGui.QGuiApplication.screens():
            geometry, area = screen.geometry(), screen.availableGeometry()
            result.append(
                {
                    "name": screen.name(),
                    "x": geometry.x(),
                    "y": geometry.y(),
                    "width": geometry.width(),
                    "height": geometry.height(),
                    "workX": area.x(),
                    "workY": area.y(),
                    "workWidth": area.width(),
                    "workHeight": area.height(),
                    "scale": float(screen.devicePixelRatio()),
                    "primary": screen is primary,
                }
            )
        return result

    def current_screen_info(self) -> dict[str, Any]:
        screen = self.screen() or QtGui.QGuiApplication.primaryScreen()
        if screen is None:
            return {}
        geometry = screen.geometry()
        for info in self.screens_info():
            if info["name"] == screen.name() and info["width"] == geometry.width():
                return info
        return {
            "name": screen.name(),
            "x": geometry.x(),
            "y": geometry.y(),
            "width": geometry.width(),
            "height": geometry.height(),
        }

    def begin_system_move(self) -> bool:
        """交给系统拖窗（X11 / macOS 可用）；Windows 走原生 WM_NCHITTEST 命中。"""
        handle = self.windowHandle()
        if handle is None:
            return False
        return bool(handle.startSystemMove())

    def move_to(self, x: int, y: int) -> None:
        self.move(int(x), int(y))

    def resize_to(self, width: int, height: int) -> None:
        w = max(int(width), self.minimumWidth())
        h = max(int(height), self.minimumHeight())
        self.resize(w, h)

    def move_by(self, dx: int, dy: int) -> None:
        self.move(self.x() + int(dx), self.y() + int(dy))

    def _schedule_state(self) -> None:
        """状态变化合并 60ms 后派发宿主事件 ``windowState``（壳据此发 window:state）。"""
        if self._state_dirty:
            return
        self._state_dirty = True

        def flush() -> None:
            self._state_dirty = False
            try:
                AxonEvent.dispatch_event(
                    "windowState",
                    {"webName": self.web_name, "state": self.host_window_state()},
                )
            except Exception:  # noqa: BLE001 - 监听器异常不影响窗口
                pass

        QTimer.singleShot(60, flush)

    def moveEvent(self, event: QtGui.QMoveEvent) -> None:  # noqa: N802 - Qt 命名
        super().moveEvent(event)
        self._schedule_state()

    def resizeEvent(self, event: QtGui.QResizeEvent) -> None:  # noqa: N802 - Qt 命名
        super().resizeEvent(event)
        self._schedule_state()

    def changeEvent(self, event: QEvent, /) -> None:  # noqa: N802 - Qt 命名
        if event.type() == QEvent.Type.WindowStateChange:
            self._schedule_state()
        super().changeEvent(event)

    def focusInEvent(self, event: QtGui.QFocusEvent) -> None:  # noqa: N802 - Qt 命名
        super().focusInEvent(event)
        self._schedule_state()

    def focusOutEvent(self, event: QtGui.QFocusEvent) -> None:  # noqa: N802 - Qt 命名
        super().focusOutEvent(event)
        self._schedule_state()

    def popup_menu(self, spec: dict[str, Any], request_id: str) -> None:
        """弹原生菜单（不阻塞）；选中项以宿主事件 ``windowMenu`` 回传。"""
        from PySide6.QtGui import QCursor

        payload: dict[str, Any] = dict(spec or {})
        builder = _ShellMenuBuilder(self, request_id)
        menu = builder.build(payload)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        if self._active_menu is not None:
            self._active_menu.close()
        self._active_menu = menu
        self._last_menu = menu
        x, y = payload.get("x"), payload.get("y")
        if isinstance(x, (int, float)) and isinstance(y, (int, float)):
            anchor = self.mapToGlobal(QPoint(int(x), int(y)))
        else:
            anchor = QCursor.pos()
        menu.popup(anchor)

    def close_menu(self) -> None:
        if self._active_menu is not None:
            self._active_menu.close()
            self._active_menu = None

    def system_menu(self, x: Optional[int] = None, y: Optional[int] = None) -> bool:
        """在指定位置弹原生窗口菜单（Windows 才有；其它平台返回 False）。"""
        if HOST_PLATFORM != "win32":
            return False
        try:
            from ctypes import wintypes

            user32 = ctypes.windll.user32  # type: ignore[attr-defined]
            user32.GetSystemMenu.restype = wintypes.HMENU
            user32.GetSystemMenu.argtypes = [wintypes.HWND, wintypes.BOOL]
            user32.TrackPopupMenu.restype = ctypes.c_int
            user32.TrackPopupMenu.argtypes = [
                wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int,
                ctypes.c_int, wintypes.HWND, ctypes.c_void_p,
            ]
            user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]

            hwnd = wintypes.HWND(int(self.winId()))
            menu = user32.GetSystemMenu(hwnd, False)
            if not menu:
                return False
            maximized = self.isMaximized()
            user32.EnableMenuItem(menu, 0xF120, 0 if maximized else 0x1)   # SC_RESTORE
            user32.EnableMenuItem(menu, 0xF030, 0x1 if maximized else 0)   # SC_MAXIMIZE
            origin = self.mapToGlobal(QPoint(0, 0))
            px = origin.x() + (int(x) if isinstance(x, (int, float)) else 40)
            py = origin.y() + (int(y) if isinstance(y, (int, float)) else 40)
            cmd = user32.TrackPopupMenu(menu, 0x0100 | 0x0002 | 0x0004 | 0x0008, px, py, 0, hwnd, None)
            if cmd:
                user32.PostMessageW(hwnd, 0x0112, cmd, 0)
            return True
        except Exception:  # noqa: BLE001
            return False

    def _emit_menu_selected(self, request_id: str, item_id: Optional[str]) -> None:
        """菜单选中项通过宿主事件 ``windowMenu`` 出去（壳负责转成 JS 的 window:menu）。"""
        try:
            AxonEvent.dispatch_event(
                "windowMenu",
                {"webName": self.web_name, "requestId": request_id, "id": item_id},
            )
        except Exception:  # noqa: BLE001 - 监听器异常不影响窗口
            pass

    def _loadStarted(self) -> None:
        # 重新加载/跳转: 前端通道需要重新握手, 事件重新攒
        self._load_generation += 1
        self._js_codec = False
        self._page_loaded = False
        self._js_ready = False
        self._load_finished_dispatched = False

    def _loadFinished(self, ok: bool = True) -> None:
        self.last_load = {"ok": bool(ok), "url": self.url().toString()}
        if not ok:
            # 加载失败（404 / 连不上 / 被拦截）: 不能算「页面已加载」。
            # 以前这里不看 ok, 失败也被当成已加载, 于是症状只剩「通道一直不就绪」,
            # 看不出是哪一步。现在记下 url 并派发 loadFailed, 页面保持未就绪。
            self._page_loaded = False
            AxonEvent.dispatch_event(
                "loadFailed",
                {
                    "webName": self.web_name,
                    "url": self.last_load["url"],
                },
            )
            return
        self._page_loaded = True
        self.render_crashed = False
        # 页面活过一段时间才算「稳住了」，这时才把崩溃计数清零；
        # 否则「崩-重载-崩」的循环每次重载都会把计数归零，永远停不下来。
        generation = self._load_generation
        QTimer.singleShot(5000, lambda: self._mark_stable(generation))
        self._dispatch_load_finished()

    def _mark_stable(self, generation: int) -> None:
        if generation != self._load_generation:
            return
        if self.render_crashed or not self._js_ready:
            return
        self._crash_count = 0

    def _on_render_process_terminated(
        self,
        status: QWebEnginePage.RenderProcessTerminationStatus,
        exit_code: int,
    ) -> None:
        """渲染进程退出：了结未完成的调用 → 派发事件 → 按策略重载。

        以前这里什么都不做：渲染进程崩掉之后窗口就是一张白纸，Python 侧发给
        它的调用永远等不到回包（没写 ``timeout`` 就是死锁），前端也不知道自己
        已经死了。现在三件事都做，并且把「崩了几次」记下来避免重载死循环。
        """
        super()._on_render_process_terminated(status, exit_code)
        # 基类只记 status/exitCode/normal; 崩溃报告里最缺的恰恰是「哪个窗口、哪个页面」
        if self.last_crash is not None:
            self.last_crash["webName"] = self.web_name
            self.last_crash["url"] = self.url().toString()
        last = self.last_crash or {}
        if last.get("normal"):
            return
        from ...AxonPYCall import fail_pending_for

        status_name = str(last.get("status", ""));
        failed = fail_pending_for(
            self.web_name,
            f"渲染进程退出（{status_name}, exit={exit_code}），回包不会再来了",
        )
        # 通道要重新握手：标志位回到初始态，等页面重载后重新报到
        self._js_ready = False
        self._js_codec = False
        self._page_loaded = False
        self._load_finished_dispatched = False
        will_reload = self._should_reload_after_crash()
        AxonEvent.dispatch_event(
            "renderProcessCrashed",
            {
                "webName": self.web_name,
                "status": status_name,
                "exitCode": exit_code,
                "failedCalls": failed,
                "willReload": will_reload,
            },
        )
        if will_reload:
            QTimer.singleShot(0, self.reload)

    def _should_reload_after_crash(self) -> bool:
        if self.options.get("crash_recovery", "reload") != "reload":
            return False
        limit = int(self.options.get("crash_reload_limit", 3))
        self._crash_count += 1
        return self._crash_count <= limit

    def mark_js_channel_ready(self) -> None:
        self._js_ready = True
        self._dispatch_load_finished()

    def _dispatch_load_finished(self) -> None:
        if (
            self._page_loaded
            and self._js_ready
            and not self._load_finished_dispatched
        ):
            self._load_finished_dispatched = True
            # 延后一轮: 前端 await AxonInit() 之后还要注册监听器
            QTimer.singleShot(
                0,
                lambda: AxonEvent.dispatch_js_event(self.web_name, "loadFinished"),
            )

    def contextMenuEvent(self, arg__1: QtGui.QContextMenuEvent, /) -> None:
        AxonEvent.dispatch_js_event(
            self.web_name,
            "contextMenu",
            [
                {
                    "reason": arg__1.reason().value,
                    "globalPos": {
                        "x": arg__1.globalPos().x(),
                        "y": arg__1.globalPos().y(),
                    },
                    "pos": {
                        "x": arg__1.pos().x(),
                        "y": arg__1.pos().y(),
                    },
                }
            ],
        )
        if not self.options.get("disable_native_context_menu", False):
            super().contextMenuEvent(arg__1)

    def dragEnterEvent(self, e: QtGui.QDragEnterEvent, /) -> None:
        AxonEvent.dispatch_js_event(self.web_name, "dragEnter", [QDropEventToDict(e)])
        super().dragEnterEvent(e)

    def dragMoveEvent(self, e: QtGui.QDragMoveEvent, /) -> None:
        AxonEvent.dispatch_js_event(self.web_name, "dragMove", [QDropEventToDict(e)])
        super().dragMoveEvent(e)

    def dropEvent(self, e: QtGui.QDropEvent, /) -> None:
        AxonEvent.dispatch_js_event(self.web_name, "drop", [QDropEventToDict(e)])
        super().dropEvent(e)

    def dragLeaveEvent(self, e: QtGui.QDragLeaveEvent, /) -> None:
        AxonEvent.dispatch_js_event(self.web_name, "dragLeave")
        super().dragLeaveEvent(e)


class _ShellMenuBuilder:
    """把前端传来的菜单描述翻译成 QMenu，并把选中项回传给前端。"""

    def __init__(self, window: AxonGUI, request_id: str) -> None:
        self.window = window
        self.request_id = request_id

    def build(self, spec: dict[str, Any]) -> Any:
        from PySide6.QtWidgets import QMenu

        menu = QMenu(self.window)
        title = spec.get("title")
        if title:
            menu.setTitle(str(title))
        self._fill(menu, spec.get("items") or [])
        return menu

    def _fill(self, menu: Any, items: Sequence[dict[str, Any]]) -> None:
        from PySide6.QtGui import QAction, QActionGroup, QKeySequence

        group: Optional[Any] = None
        for item in items:
            kind = str(item.get("kind") or "normal")
            if kind == "separator":
                menu.addSeparator()
                continue
            action = QAction(str(item.get("label") or ""), menu)
            action.setData(item.get("id"))
            if item.get("shortcut"):
                action.setShortcut(QKeySequence(str(item["shortcut"])))
            if item.get("disabled"):
                action.setEnabled(False)
            if kind == "check":
                action.setCheckable(True)
                action.setChecked(_as_bool(item.get("checked")))
            elif kind == "radio":
                if group is None:
                    group = QActionGroup(menu)
                    group.setExclusive(True)
                action.setCheckable(True)
                action.setActionGroup(group)
                action.setChecked(_as_bool(item.get("checked")))
            if item.get("submenu"):
                action.setMenu(self.build({"items": item["submenu"] or []}))
            # 每个 action 自己上报：不依赖 QMenu.triggered（离屏/提前关闭时菜单可能已失效）
            action.triggered.connect(
                lambda _checked=False, act=action: self._on_triggered(act)
            )
            menu.addAction(action)


    def _on_triggered(self, action: Any) -> None:
        from PySide6.QtWidgets import QMenu

        item_id = action.data()
        menu = action.parent()
        while isinstance(menu, QMenu):
            menu.close()
            menu = menu.parent()
        self.window._active_menu = None
        self.window._emit_menu_selected(
            self.request_id, None if item_id is None else str(item_id)
        )


def _as_bool(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def QDropEventToDict(e: QtGui.QDropEvent) -> dict[str, object]:
    return {
        "mimeData": {
            "urls": [u.toLocalFile() for u in e.mimeData().urls()],
            "text": e.mimeData().text(),
            "html": e.mimeData().html(),
            "formats": e.mimeData().formats(),
        },
        "pos": {
            "x": e.pos().x(),
            "y": e.pos().y(),
        },
        "posF": {
            "x": e.posF().x(),
            "y": e.posF().y(),
        },
        "modifiers": e.keyboardModifiers().value,
        "keyboardModifiers": e.keyboardModifiers().value,
        "buttons": e.mouseButtons().value,
        "mouseButtons": e.mouseButtons().value,
        "dropAction": e.dropAction().value,
        "possibleActions": e.possibleActions().value,
        "proposedAction": e.proposedAction().value,
    }
