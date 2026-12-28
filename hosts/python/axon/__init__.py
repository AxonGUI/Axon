"""AxonGUI 公共 API（宿主无关）。

Qt 宿主专属的类（``AxonGUI`` / ``AxonGUIOptions`` / ``AxonMagicGUI``）在
``axon.hosts.pyside6`` 里；这个顶层模块不导入 Qt，任何宿主都可以直接用
``axon`` 的宿主无关 API。
"""

from __future__ import annotations

from typing import Any

from .ui import ui_call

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
from .AxonKernel import AxonController
from .AxonPYCall import AxonCall
from .AxonRemote import RemoteController, RemoteControllerError, RemoteControllers
from .AxonStore import AxonStore
from .tools import (
    ToolArgumentError,
    ToolCallContext,
    ToolError,
    ToolNotFoundError,
    ToolRegistry,
    ToolResult,
    ToolSchemaError,
    ToolSpec,
    tool,
)

# 跨窗口调用（模块级 API：AxonCross.windows() / call() / broadcast() / emit()）
from . import AxonCross
# 大块二进制（图片/PDF/视频）走 axon:// URL，不占消息通道
from . import AxonAsset

# 导入以注册宿主无关的跨窗口控制器（AxonCrossCallHandler）
from . import AxonCrossHandler  # noqa: F401  # pyright: ignore[reportUnusedImport]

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
    "RemoteController",
    "RemoteControllers",
    "RemoteControllerError",
    "AxonStore",
    "ToolArgumentError",
    "ToolCallContext",
    "ToolError",
    "ToolNotFoundError",
    "ToolRegistry",
    "ToolResult",
    "ToolSchemaError",
    "ToolSpec",
    "tool",
    "ui_call",
]


_QT_MOVED = {
    "AxonGUI": "axon.hosts.pyside6.AxonGUI",
    "AxonGUIOptions": "axon.hosts.pyside6.AxonGUI",
    "AxonMagicGUI": "axon.hosts.pyside6.magicgui",
}


def __getattr__(name: str) -> Any:
    """旧 Qt 顶层导入给出迁移提示（已从顶层移除，不再提供兼容层）。"""
    if name in _QT_MOVED:
        raise AttributeError(
            f"axon.{name} 已从顶层移除（7.0.0 破坏性变更）；请从 {_QT_MOVED[name]} 导入"
        )
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
