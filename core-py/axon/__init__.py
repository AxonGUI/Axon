"""AxonGUI 公共 API。

装 Qt 的环境里行为与以前完全一致（全部立即导入）。**没装 PySide6** 时这个包
仍可导入，只是不提供 Qt 相关名字——这样 ``axon.hosts.host`` / ``axon.AxonKernel``
可以在第二个宿主（pywebview 等）里单独使用，而不必先装 Qt。
"""

from __future__ import annotations

import importlib.util
from typing import TYPE_CHECKING, Any

# 只探测、不导入：避免把 PySide6 拉进无 Qt 环境（也避免未使用导入告警）。
_HAS_QT = importlib.util.find_spec("PySide6") is not None

from .ui import ui_call

if TYPE_CHECKING or _HAS_QT:
    from .Axon import Axon
    from .AxonError import (
        AxonChannelLostError,
        AxonError,
        AxonNotConnectedError,
        AxonTimeoutError,
        AxonWindowNotReadyError,
        JSRuntimeError,
    )
    from .AxonEvent import AxonEvent
    from .AxonGUI import AxonGUI, AxonGUIOptions
    from .AxonJSCallHandler import AxonController
    from .AxonMagicGUI import AxonMagicGUI  # pyright: ignore
    from .AxonPYCall import AxonCall
    from .AxonRemote import RemoteController, RemoteControllerError, RemoteControllers
    from .AxonStore import AxonStore

    # 跨窗口调用（模块级 API：AxonCross.windows() / call() / broadcast() / emit()）
    from . import AxonCross
    # 大块二进制（图片/PDF/视频）走 axon:// URL，不占消息通道
    from . import AxonAsset

# 显式声明导出面: 让类型检查器（pyright/mypy）知道这些是「重新导出」而非未使用导入，
# 也让 `from axon import *` 只拿到这些。
__all__ = [
    "Axon",
    "AxonAsset",
    "AxonCall",
    "AxonController",
    "AxonError",
    "AxonChannelLostError",
    "AxonNotConnectedError",
    "AxonTimeoutError",
    "AxonWindowNotReadyError",
    "JSRuntimeError",
    "AxonCross",
    "AxonEvent",
    "AxonGUI",
    "AxonGUIOptions",
    "AxonMagicGUI",
    "RemoteController",
    "RemoteControllers",
    "RemoteControllerError",
    "AxonStore",
    "ui_call",
]


def __getattr__(name: str) -> Any:
    """无 Qt 环境下的说明性报错（装 Qt 时所有名字都已就位，不会走到这里）。"""
    if name in __all__:
        raise AttributeError(
            f"axon.{name} 需要 PySide6；未安装 Qt 时只有 axon.hosts.host / axon.AxonKernel 可用"
        )
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
