"""PySide6 宿主（Step 1a：薄壳）。

它不复制任何逻辑，只是把已有的 ``AxonGUI`` / ``AxonEvent`` / ``AxonController``
收成一份契约，让应用与测试可以只对着 ``AxonHost`` 编程。行为与直接使用
``AxonGUI`` 完全一致——这一版的目标是「有缝」，不是「换实现」。
"""

from __future__ import annotations

from concurrent.futures import Future

from ...AxonError import AxonNotConnectedError
from ...AxonEvent import AxonEvent
from .AxonGUI import AxonGUI as _AxonGUIClass, AxonGUIOptions
from .magicgui import AxonMagicGUI
from ...AxonKernel import AxonController
from ..host import EventCallback, set_active_host

from typing import cast, Any

__all__ = ["AxonGUI", "AxonGUIOptions", "AxonMagicGUI", "Pyside6Host", "host", "PYSIDE6_CAPS"]

# 与设计文档 caps 矩阵的 qt 列一致。
PYSIDE6_CAPS = frozenset(
    {
        "codec",
        "window.multi",
        "window.control",
        "window.screens",
        "window.frameless",
        "window.drag",
        "window.menu",
        "scheme.range",
        "asset",
        "renderCrash",
    }
)


class Pyside6Host:
    name = "pyside6"

    def __init__(self) -> None:
        # ui_call 通过活跃宿主投递；Qt 宿主一建就登记
        set_active_host(self)

    def caps(self) -> frozenset[str]:
        return PYSIDE6_CAPS

    def open_window(
        self, name: str, url: str, options: AxonGUIOptions | None = None
     ) -> _AxonGUIClass:
        return _AxonGUIClass(name, url, options)

    def close_window(self, name: str) -> None:
        window = _AxonGUIClass.get_web(name)
        if window is not None:
            window.close()

    def windows(self) -> list[str]:
        return _AxonGUIClass.windows()

    def eval(self, name: str, js: str) -> None:
        self._window(name).page().runJavaScript(js)

    def on(self, event: str, callback: EventCallback) -> None:
        AxonEvent.add_listener(event, callback)

    def off(self, event: str, callback: EventCallback) -> None:
        AxonEvent.remove_listener(event, callback)

    def register_controller(
        self,
        controller: object,
        web_name: str = "*",
        id: str | None = None,
    ) -> None:
        AxonController.register(controller, web_name, id)

    def window_control(self, name: str, op: str, **kwargs: Any) -> Any:
        return self.run_on_ui(self._control_ui, name, op, kwargs).result(5.0)

    def _control_ui(self, name: str, op: str, kwargs: dict[str, Any]) -> Any:
        from PySide6.QtWidgets import QApplication

        window = self._window(name)
        if op == "minimize":
            window.showMinimized()
        elif op == "maximize":
            window.showMaximized()
        elif op == "restore":
            window.showNormal()
        elif op == "close":
            window.close()
        elif op == "toggle_maximize":
            if window.isMaximized():
                window.showNormal()
            else:
                window.showMaximized()
            return window.isMaximized()
        elif op == "toggle_fullscreen":
            if window.isFullScreen():
                window.showNormal()
            else:
                window.showFullScreen()
        elif op == "fullscreen":
            if bool(kwargs.get("on", True)):
                window.showFullScreen()
            else:
                window.showNormal()
        elif op == "flash":
            return bool(QApplication.alert(window, int(kwargs.get("msec", 0))))
        elif op == "set_opacity":
            window.set_opacity_value(float(kwargs.get("value", 1.0)))
        elif op == "always_on_top":
            window.set_always_on_top(bool(kwargs.get("on", True)))
        elif op == "skip_taskbar":
            window.apply_skip_taskbar(bool(kwargs.get("on", True)))
        elif op == "set_title":
            window.setWindowTitle(str(kwargs.get("title", "")))
        elif op == "set_min_size":
            window.set_min_size(int(kwargs.get("width", 0)), int(kwargs.get("height", 0)))
        elif op == "set_max_size":
            window.set_max_size(int(kwargs.get("width", 0)), int(kwargs.get("height", 0)))
        elif op == "set_resizable":
            window.set_resizable(bool(kwargs.get("on", True)))
        elif op == "show":
            window.show()
        elif op == "hide":
            window.hide()
        elif op == "activate":
            window.show()
            window.raise_()
            window.activateWindow()
        elif op == "center":
            window.center_on_current_screen()
        elif op == "set_bounds":
            window.set_bounds(
                int(kwargs.get("x", window.x())),
                int(kwargs.get("y", window.y())),
                int(kwargs.get("width", window.width())),
                int(kwargs.get("height", window.height())),
            )
        elif op == "move_to":
            window.move_to(int(kwargs.get("x", window.x())), int(kwargs.get("y", window.y())))
        elif op == "resize_to":
            window.resize_to(
                int(kwargs.get("width", window.width())),
                int(kwargs.get("height", window.height())),
            )
        elif op == "move_by":
            window.move_by(int(kwargs.get("dx", 0)), int(kwargs.get("dy", 0)))
        elif op == "close_guard":
            window.set_close_guard(bool(kwargs.get("on", True)))
        elif op == "confirm_close":
            window.confirm_close()
        elif op == "begin_system_move":
            return bool(window.begin_system_move())
        elif op == "system_menu":
            return bool(window.system_menu(kwargs.get("x"), kwargs.get("y")))
        else:
            from ...AxonError import AxonCapabilityError

            raise AxonCapabilityError(f"Qt 宿主不支持窗口操作: {op}")
        return None

    def window_state(self, name: str) -> dict[str, object]:
        return cast(dict[str, object], self.run_on_ui(self._state_ui, name).result(5.0))

    def _state_ui(self, name: str) -> dict[str, object]:
        return self._window(name).host_window_state()

    def screens(self) -> list[dict[str, object]]:
        return list(cast(list[dict[str, object]], self.run_on_ui(_AxonGUIClass.screens_info).result(5.0)))

    def set_drag_regions(self, name: str, regions: Any) -> None:
        self.run_on_ui(self._window(name).set_drag_regions, regions).result(5.0)

    def popup_menu(self, name: str, spec: dict[str, Any], request_id: str) -> None:
        self.run_on_ui(self._window(name).popup_menu, spec, request_id).result(5.0)

    def close_menu(self, name: str) -> None:
        self.run_on_ui(self._window(name).close_menu).result(5.0)

    def run_on_ui(
        self, func: EventCallback, *args: object, **kwargs: object
    ) -> Future[object]:
        from PySide6.QtCore import QCoreApplication, QThread

        from .magicgui import AxonMagicGUI

        app = QCoreApplication.instance()
        future: Future[object] = Future()
        if app is not None and QThread.currentThread() is app.thread():
            try:
                future.set_result(func(*args, **kwargs))
            except Exception as exc:  # noqa: BLE001 - 语义：异常进 Future
                future.set_exception(exc)
            return future
        if AxonMagicGUI.instance is None:
            raise AxonNotConnectedError(
                "Qt 主线程还没有投递器：请先在主线程创建 AxonGUI / AxonMagicGUI"
            )
        return AxonMagicGUI.run(func, *args, **kwargs)

    def _window(self, name: str ) -> _AxonGUIClass:
        window = _AxonGUIClass.get_web(name)
        if window is None:
            raise AxonNotConnectedError(f"窗口不存在: {name}")
        return window


host = Pyside6Host()

# 公开入口与 Pyside6Host 同处这个模块；内部用别名避免与同名子模块冲突。
AxonGUI = _AxonGUIClass
