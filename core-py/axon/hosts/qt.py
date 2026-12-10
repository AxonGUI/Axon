"""PySide6 宿主（Step 1a：薄壳）。

它不复制任何逻辑，只是把已有的 ``AxonGUI`` / ``AxonEvent`` / ``AxonController``
收成一份契约，让应用与测试可以只对着 ``AxonHost`` 编程。行为与直接使用
``AxonGUI`` 完全一致——这一版的目标是「有缝」，不是「换实现」。
"""

from __future__ import annotations

from concurrent.futures import Future

from ..AxonError import AxonNotConnectedError
from ..AxonEvent import AxonEvent
from ..AxonGUI import AxonGUI, AxonGUIOptions
from ..AxonJSCallHandler import AxonController
from ..host import EventCallback, set_active_host

# 与设计文档 caps 矩阵的 qt 列一致。
_QT_CAPS = frozenset(
    {
        "sync",
        "window.multi",
        "window.frameless",
        "window.tray",
        "scheme.range",
        "renderCrash",
        "devtools",
    }
)


class QtHost:
    name = "qt"

    def __init__(self) -> None:
        # ui_call 通过活跃宿主投递；Qt 宿主一建就登记
        set_active_host(self)

    def caps(self) -> frozenset[str]:
        return _QT_CAPS

    def open_window(
        self, name: str, url: str, options: AxonGUIOptions | None = None
    ) -> AxonGUI:
        return AxonGUI(name, url, options)

    def close_window(self, name: str) -> None:
        window = AxonGUI.get_web(name)
        if window is not None:
            window.close()

    def windows(self) -> list[str]:
        return AxonGUI.windows()

    def eval(self, name: str, js: str) -> None:
        self._window(name).page().runJavaScript(js)

    def on(self, event: str, callback: EventCallback) -> None:
        AxonEvent.add_listener(event, callback)

    def off(self, event: str, callback: EventCallback) -> None:
        AxonEvent.remove_listener(event, callback)

    def register_controller(self, controller: object) -> None:
        AxonController.register(controller)

    def run_on_ui(
        self, func: EventCallback, *args: object, **kwargs: object
    ) -> Future[object]:
        from PySide6.QtCore import QCoreApplication, QThread

        from .qt_magicgui import AxonMagicGUI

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

    def _window(self, name: str) -> AxonGUI:
        window = AxonGUI.get_web(name)
        if window is None:
            raise AxonNotConnectedError(f"窗口不存在: {name}")
        return window


host = QtHost()
