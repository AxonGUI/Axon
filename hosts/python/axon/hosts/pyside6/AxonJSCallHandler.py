"""JS -> Python：QWebChannel 适配层。

分发逻辑在 ``AxonKernel.Kernel``（不依赖 Qt）；这里只做三件事：把 ``onCall``
转给内核、把内核攒好的回包队列搬回 Qt 主线程、把结果发给 ``returnReceiver``
信号。跨窗口控制器 ``AxonCrossCallHandler`` 在宿主无关的
``axon.AxonCrossHandler`` 里。
"""

from __future__ import annotations

from typing import Any, Mapping

from PySide6.QtCore import QMetaObject, QObject, Qt, Signal, Slot

from ...AxonKernel import Kernel, WebName


class AxonJSCallHandler(QObject):
    """QWebChannel 对象 ``AxonJSCallHandler``：页面里的调用从这里进来。"""

    # 单条回包：一条消息一个结果
    returnReceiverSignal = Signal(list)
    # 批量回包：一条消息带 N 个结果。JS 侧连接这个可以少收 N-1 条消息
    returnReceiverBatchSignal = Signal(list)

    def __init__(self) -> None:
        super().__init__()
        self._kernel = Kernel(
            codec_probe=self._codec_probe,
            schedule_flush=self._schedule_flush,
            send=self._send,
        )

    def _codec_probe(self, web_name: str) -> bool:
        return _qt_codec_probe(web_name)

    @staticmethod
    def _outbound(web_name: WebName, value: Any) -> Any:
        """兼容旧调用面：出站编码的唯一实现在 ``Kernel.outbound``。"""
        return Kernel(
            codec_probe=_qt_codec_probe,
            schedule_flush=lambda: None,
            send=lambda items: None,
        ).outbound(web_name, value)

    def _schedule_flush(self) -> None:
        QMetaObject.invokeMethod(
            self, "_flush_pending", Qt.ConnectionType.QueuedConnection
        )

    def _send(self, items: list[list[Any]]) -> None:
        if len(items) == 1:
            self.returnReceiverSignal.emit(items[0])
        else:
            self.returnReceiverBatchSignal.emit(items)

    @Slot(dict)
    def onCall(self, data: Mapping[str, Any]) -> None:
        self._kernel.on_call(data)

    @Slot()
    def _flush_pending(self) -> None:
        self._kernel.flush()


def _qt_codec_probe(web_name: str) -> bool:
    from .AxonGUI import AxonGUI  # 局部导入：避免循环依赖

    web = AxonGUI.get_web(web_name)
    return bool(web is not None and getattr(web, "_js_codec", False))


__all__ = ["AxonJSCallHandler"]
