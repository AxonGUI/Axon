"""宿主包。

Qt 宿主是可选依赖：这里用 PEP 562 的模块级 `__getattr__` 延迟导入，这样
`from axon.hosts.pywebview import AxonBridge` 不会连带 import PySide6（CI 上
没有 libEGL 的机器也能跑宿主无关的逻辑）。
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .pyside6 import AxonMagicGUI, Pyside6Host, host

__all__ = ["AxonMagicGUI", "Pyside6Host", "host"]

_LAZY = {"Pyside6Host": ".pyside6", "host": ".pyside6", "AxonMagicGUI": ".pyside6.magicgui"}


def __getattr__(name: str) -> Any:
    module = _LAZY.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(module, __name__), name)
    globals()[name] = value
    return value
