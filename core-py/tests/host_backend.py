"""验证台的宿主后端接口。

验证台（`run_web_tests.py`）只依赖这里的方法，不直接依赖 Qt；
这样同一套断言可以换到 pywebview / Tauri 等宿主上跑。
"""

from __future__ import annotations

import sys
from typing import Any, Callable


class HostBackend:
    """一个宿主后端：创建窗口、加载页面、执行 JS、提供事件循环。"""

    name = "base"

    def __init__(self, url: str) -> None:
        self.url = url

    def start(self, on_loaded: Callable[[bool], None]) -> None:
        """创建应用与窗口并开始加载；加载完成（或失败）时调用 on_loaded(ok)。"""
        raise NotImplementedError

    def eval_js(self, script: str, callback: Callable[[object], None]) -> None:
        """在页面里执行 JS，结果回调到 callback。"""
        raise NotImplementedError

    def call_later(self, ms: int, fn: Callable[[], None]) -> None:
        """把 fn 排到宿主事件循环的 ms 毫秒之后。"""
        raise NotImplementedError

    def run(self) -> None:
        """阻塞运行宿主事件循环，直到 quit()。"""
        raise NotImplementedError

    def quit(self) -> None:
        raise NotImplementedError

    def expected_caps(self) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """(必须出现的能力, 必须不出现的能力)。"""
        raise NotImplementedError


class QtBackend(HostBackend):
    """真实的 QWebEngine + QWebChannel。"""

    name = "qt"

    def __init__(self, url: str) -> None:
        super().__init__(url)
        self.app: Any = None
        self.view: Any = None

    def start(self, on_loaded: Callable[[bool], None]) -> None:
        from PySide6.QtWidgets import QApplication

        from axon import AxonGUI, AxonMagicGUI

        import controllers as ctl

        self.app = QApplication.instance() or QApplication(sys.argv)
        AxonMagicGUI()
        self.view = AxonGUI(ctl.TEST_WEB, self.url)
        self.view.resize(1100, 720)
        self.view.loadFinished.connect(on_loaded)

    def eval_js(self, script: str, callback: Callable[[object], None]) -> None:
        assert self.view is not None
        self.view.page().runJavaScript(script, callback)

    def call_later(self, ms: int, fn: Callable[[], None]) -> None:
        from PySide6.QtCore import QTimer

        QTimer.singleShot(ms, fn)

    def show(self) -> None:
        assert self.view is not None
        self.view.show()

    def run(self) -> None:
        assert self.app is not None
        self.app.exec()

    def quit(self) -> None:
        assert self.app is not None
        self.app.quit()

    def expected_caps(self) -> tuple[tuple[str, ...], tuple[str, ...]]:
        return ("window.control", "scheme.range"), ("sync",)


class PyWebviewBackend(HostBackend):
    """真实的 pywebview + WebKitGTK（CI 的 xvfb 里跑，本机不装 GTK）。"""

    name = "pywebview"

    def __init__(self, url: str) -> None:
        super().__init__(url)
        self.host: Any = None
        self.window: Any = None
        self._done = False

    def start(self, on_loaded: Callable[[bool], None]) -> None:
        import threading
        import time

        from axon import AxonKernel
        from axon.hosts.pywebview import PyWebviewHost

        import controllers as ctl

        self.host = PyWebviewHost()
        # 把验证台注册过的控制器搬进 pywebview 宿主的表里（按 id）
        for web, table in AxonKernel.controllerDict.items():
            if web in ("*", ctl.TEST_WEB):
                for cid, obj in table.items():
                    self.host._controllers.setdefault(cid, obj)  # private 表：验证台用
        self.window = self.host.open_window(ctl.TEST_WEB, self.url)

        def boot() -> None:
            self.host.start(gui="gtk")

        threading.Thread(target=boot, daemon=True).start()

        def wait_ready() -> None:
            deadline = time.time() + 120
            while time.time() < deadline:
                try:
                    if self.window.evaluate_js("!!window.__axonBooted"):
                        on_loaded(True)
                        return
                except Exception:  # noqa: BLE001 - 窗口还没就绪
                    pass
                time.sleep(0.25)
            on_loaded(False)

        threading.Thread(target=wait_ready, daemon=True).start()

    def eval_js(self, script: str, callback: Callable[[object], None]) -> None:
        import threading

        def run() -> None:
            try:
                callback(self.window.evaluate_js(script))
            except Exception:  # noqa: BLE001 - 页面正在销毁
                callback(None)

        threading.Thread(target=run, daemon=True).start()

    def call_later(self, ms: int, fn: Callable[[], None]) -> None:
        import threading

        threading.Timer(ms / 1000.0, fn).start()

    def run(self) -> None:
        import threading

        event = threading.Event()
        self._quit_event = event  # type: ignore[attr-defined]
        event.wait()

    def quit(self) -> None:
        self._done = True
        try:
            self.window.destroy()
        except Exception:  # noqa: BLE001
            pass
        event = getattr(self, "_quit_event", None)
        if event is not None:
            event.set()

    def expected_caps(self) -> tuple[tuple[str, ...], tuple[str, ...]]:
        return ("window.frameless",), ("window.tray", "sync")
