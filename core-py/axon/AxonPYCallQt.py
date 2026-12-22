"""Qt 专属：QWebChannel 对象 ``AxonPYCall``。

JS 回包逻辑在宿主无关的 ``AxonPYCall.return_receiver``；这里只提供 Qt 需要
的 ``QObject`` + 信号外壳。没装 PySide6 时本模块导入失败，调用方退回无 Qt 实现。
"""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal, Slot

from .AxonPYCall import JSRetData, return_receiver


class AxonPYCall(QObject):
    """QWebChannel 对象 ``AxonPYCall``：JS 回包从这里进来。"""

    onCallSignal = Signal(dict)
    hasControllerSignal = Signal(dict)

    @Slot(dict)
    def returnReceiver(self, data: JSRetData) -> None:
        return_receiver(data)
