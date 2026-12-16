"""宿主契约（AxonHost）。

设计见 ``docs/design/host-protocol.md``。这里只落 Step 1a 需要的部分：窗口、
求值、事件、能力、控制器注册。``register_scheme`` / ``serve`` 留到第二个宿主
（pywebview）接入时再收——Qt 的 scheme 目前是进程级注册（``AxonEngineView``
导入即注册 ``axon://``），没有可供抽象的对象；事件循环由应用自己起。
"""

from __future__ import annotations

from concurrent.futures import Future
from typing import Any, Callable, Protocol, Sequence, runtime_checkable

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
        """宿主能力集（``sync`` / ``window.frameless`` / ``renderCrash`` …）。"""
        ...

    def register_controller(
        self,
        controller: object,
        web_name: str = "*",
        id: str | None = None,
    ) -> None:
        """把一个控制器实例注册到宿主内核（按 ``web_name`` 限定归属窗口）。

        ``web_name="*"`` 是对所有窗口可见的全局控制器（AxonEvent / AxonStore 这类）；
        指定窗口名的只在该窗口的调用里可见 —— 窗口壳的 ``Axon.Window`` 就是按窗口注册的。
        """
        ...

    def window_control(self, name: str, op: str, **kwargs: Any) -> Any:
        """窗口控制（`window.control`）；不支持的操作抛 ``AxonCapabilityError``。

        操作与参数（只有 ``window.control`` 声明了才保证可用）：
        ``minimize`` / ``maximize`` / ``restore`` / ``close`` /
        ``fullscreen`` (on=True) / ``toggle_maximize`` → bool / ``toggle_fullscreen`` /
        ``flash`` (msec=0) → bool / ``set_opacity`` (value) /
        ``always_on_top`` (on=True) / ``skip_taskbar`` (on=True) /
        ``set_title`` (title) / ``set_min_size`` (width, height) /
        ``set_max_size`` (width, height) / ``set_resizable`` (on=True) /
        ``show`` / ``hide`` / ``activate`` / ``center`` /
        ``set_bounds`` (x, y, width, height) / ``move_to`` (x, y) /
        ``resize_to`` (width, height) / ``move_by`` (dx, dy) /
        ``close_guard`` (on=True) / ``confirm_close`` /
        ``begin_system_move`` → bool / ``system_menu`` (x, y) → bool。
        窗口存在与否该不该报错：窗口不存在抛 ``AxonNotConnectedError``（与 ``eval`` 一致）。
        """
        ...

    def window_state(self, name: str) -> dict[str, Any]:
        """窗口状态：visible / minimized / maximized / fullscreen / focused /
        alwaysOnTop / resizable / x / y / width / height。

        后端观测不到的状态字段返回 ``None``（不要用 False 冒充「没最小化」）。
        Qt 全可读；pywebview 的 focused 恒为 None（后端没有焦点读回），其余字段由 GTK 状态读回、
        事件 / 控制操作跟踪或窗口属性读取。
        窗口不存在抛 ``AxonNotConnectedError``（与 ``eval`` 一致）。
        """
        ...

    def screens(self) -> list[dict[str, Any]]:
        """屏幕列表：x / y / width / height / scale / primary，可选给工作区
        （``workX`` / ``workY`` / ``workWidth`` / ``workHeight``，扣掉任务栏）。
        """
        ...

    def set_drag_regions(
        self, name: str, regions: Sequence[dict[str, float]]
    ) -> None:
        """网页上报可拖拽区域（窗口坐标系 CSS 像素 ``{x, y, w, h}``）。

        需要 ``window.drag`` 声明；没声明抛 ``AxonCapabilityError``。
        """
        ...

    def popup_menu(self, name: str, spec: dict[str, Any], request_id: str) -> None:
        """弹原生菜单（不阻塞）。选中项以宿主事件 ``windowMenu`` 回传：
        ``{"webName": name, "requestId": request_id, "id": item_id|None}``。
        需要 ``window.menu`` 声明；没声明抛 ``AxonCapabilityError``。
        """
        ...

    def close_menu(self, name: str) -> None:
        """关掉该窗口当前打开的原生菜单。需要 ``window.menu`` 声明。"""
        ...

    def run_on_ui(
        self, func: Callable[..., Any], *args: Any, **kwargs: Any
    ) -> Future[Any]:
        """把可调用对象投递到宿主 UI 线程。

        在 UI 线程调用时同步执行并返回已完成的 ``Future``；其他线程调用时
        入队到宿主事件循环。异常放进 ``Future``，不向调用方抛。
        """
        ...
