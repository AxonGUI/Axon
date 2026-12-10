"""宿主契约（AxonHost）。

设计见 ``docs/design/host-protocol.md``。这里只落 Step 1a 需要的部分：窗口、
求值、事件、能力、控制器注册。``register_scheme`` / ``serve`` 留到第二个宿主
（pywebview）接入时再收——Qt 的 scheme 目前是进程级注册（``AxonEngineView``
导入即注册 ``axon://``），没有可供抽象的对象；事件循环由应用自己起。
"""

from __future__ import annotations

from concurrent.futures import Future
from typing import Any, Callable, Protocol, runtime_checkable

EventCallback = Callable[..., Any]

_active_host: "AxonHost | None" = None


def set_active_host(host: "AxonHost | None") -> None:
    """登记当前活跃宿主；``ui_call`` 按它投递（见 ui-thread-and-shell.md §3）。"""
    global _active_host
    _active_host = host


def get_active_host() -> "AxonHost | None":
    return _active_host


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

    def window_control(self, name: str, op: str, **kwargs: Any) -> None:
        """窗口控制：minimize / maximize / restore / close / fullscreen / flash /
        set_opacity / always_on_top / skip_taskbar。不支持的操作抛
        ``AxonCapabilityError``。
        """
        ...

    def window_state(self, name: str) -> dict[str, Any]:
        """窗口状态：visible / minimized / maximized / fullscreen / focused / x / y / width / height。"""
        ...

    def set_drag_regions(self, name: str, regions: list[dict[str, Any]]) -> None:
        """网页坐标系（CSS px）里的可拖动矩形；壳与前端读同一份数据。"""
        ...

    def screens(self) -> list[dict[str, Any]]:
        """屏幕列表：x / y / width / height / scale / primary。"""
        ...

    def run_on_ui(
        self, func: Callable[..., Any], *args: Any, **kwargs: Any
    ) -> Future[Any]:
        """把可调用对象投递到宿主 UI 线程。

        在 UI 线程调用时同步执行并返回已完成的 ``Future``；其他线程调用时
        入队到宿主事件循环。异常放进 ``Future``，不向调用方抛。
        """
        ...
