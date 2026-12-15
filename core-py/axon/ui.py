"""UI 线程投递（宿主无关）。

``ui_call(func, *args)`` 把调用投递到当前宿主的 UI 线程，返回
``concurrent.futures.Future``。语义见 ``docs/design/ui-thread-and-shell.md``。
"""

from __future__ import annotations

from concurrent.futures import Future
from typing import Any, Callable, TypeVar, cast

from .AxonError import AxonNotConnectedError
from .hosts.host import get_active_host  # pyright: ignore

T = TypeVar("T")


def ui_call(func: Callable[..., T], *args: Any, **kwargs: Any) -> Future[T]:
    """在宿主 UI 线程执行 ``func``。

    - 有活跃宿主：走 ``host.run_on_ui``；
    - 没有宿主但装了 Qt：回退到 ``AxonMagicGUI.run``（过渡期兼容）；
    - 两者都没有：抛 ``AxonNotConnectedError``。
    """
    host = get_active_host()
    if host is not None:
        return cast("Future[T]", host.run_on_ui(func, *args, **kwargs))
    try:
        from .hosts.pyside6.magicgui import AxonMagicGUI  # pyright: ignore
    except ModuleNotFoundError as exc:
        raise AxonNotConnectedError(
            "ui_call 需要宿主事件循环：先创建宿主（如 Pyside6Host），或在宿主实现里调用 host.run_on_ui"
        ) from exc
    if AxonMagicGUI.instance is None:
        raise AxonNotConnectedError(
            "ui_call 需要宿主 UI 线程：请先在主线程创建窗口（AxonGUI）或 AxonMagicGUI()"
        )
    return cast("Future[T]", AxonMagicGUI.run(func, *args, **kwargs))
