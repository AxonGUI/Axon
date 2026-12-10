"""宿主契约（AxonHost）。

设计见 ``docs/design/host-protocol.md``。这里只落 Step 1a 需要的部分：窗口、
求值、事件、能力、控制器注册。``register_scheme`` / ``serve`` 留到第二个宿主
（pywebview）接入时再收——Qt 的 scheme 目前是进程级注册（``AxonEngineView``
导入即注册 ``axon://``），没有可供抽象的对象；事件循环由应用自己起。
"""

from __future__ import annotations

from typing import Any, Callable, Protocol, runtime_checkable

EventCallback = Callable[..., Any]


@runtime_checkable
class AxonHost(Protocol):
    """一个宿主必须提供的最小能力集（见设计文档 §2）。"""

    name: str

    def open_window(self, name: str, url: str, options: Any = None) -> Any:
        """创建并显示窗口，返回宿主自己的窗口句柄。"""
        ...

    def close_window(self, name: str) -> None:
        """关闭窗口；窗口不存在时无副作用。"""
        ...

    def windows(self) -> list[str]:
        """还活着的窗口名。"""
        ...

    def eval(self, name: str, js: str) -> None:
        """在指定窗口执行 JS；窗口不存在时抛 ``AxonNotConnectedError``。"""
        ...

    def on(self, event: str, callback: EventCallback) -> None:
        """监听宿主事件（``renderProcessCrashed`` / ``loadFailed`` / ``windowClosed``）。"""
        ...

    def off(self, event: str, callback: EventCallback) -> None:
        """摘掉监听。"""
        ...

    def caps(self) -> frozenset[str]:
        """宿主能力集（``sync`` / ``window.tray`` / ``renderCrash`` …）。"""
        ...

    def register_controller(self, controller: object) -> None:
        """把一个控制器实例注册到宿主内核。"""
        ...
