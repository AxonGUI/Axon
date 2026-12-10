"""JS -> Python：QWebChannel 适配层。

分发逻辑在 ``AxonKernel.Kernel``（不依赖 Qt）；这里只做三件事：把 ``onCall``
转给内核、把内核攒好的回包队列搬回 Qt 主线程、把结果发给 ``returnReceiver``
信号。
"""

from __future__ import annotations

from typing import Any, Literal, Mapping, TypedDict

from PySide6.QtCore import QMetaObject, QObject, Qt, Signal, Slot

from .AxonKernel import (
    AxonController,
    CallId,
    ControllerId,
    ControllerPropName,
    JSData,
    JSBatchData,
    JSCallData,
    Kernel,
    WebName,
    controllerClassDict,
    auto_register,
    get,
    get_attr,
    get_prop,
    register,
    set_prop,
    unregister,
)

__all__ = [
    "AxonController",
    "AxonCrossCallHandler",
    "AxonJSCallHandler",
    "CallId",
    "ControllerId",
    "ControllerPropName",
    "JSBatchData",
    "JSCallData",
    "JSData",
    "WebName",
    "auto_register",
    "controllerClassDict",
    "get",
    "get_attr",
    "get_prop",
    "register",
    "set_prop",
    "unregister",
]


def _qt_codec_probe(web_name: str) -> bool:
    from .AxonGUI import AxonGUI  # 局部导入：避免循环依赖

    web = AxonGUI.get_web(web_name)
    return bool(web is not None and getattr(web, "_js_codec", False))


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


class JSCrossData(TypedDict, total=False):
    """JS 发来的跨窗口请求。``action`` 缺省时按单个调用处理（兼容旧版）。"""

    action: Literal["call", "broadcast", "windows", "emit"]
    web_name: WebName
    web_names: list[WebName]
    controller_id: ControllerId
    func: ControllerPropName
    args: list[Any]
    kwargs: dict[str, Any]
    timeout: float
    type: str
    exclude: list[WebName]


@AxonController(shared=True)
class AxonCrossCallHandler:
    """JS 之间的转接台：所有跨窗口请求都落到这里，再转给目标窗口。"""

    async def onCall(self, data: JSCrossData) -> Any:
        from . import AxonCross

        action = data.get("action") or "call"
        if action == "windows":
            return AxonCross.windows()
        if action == "call":
            return await AxonCross._wait_call(data)
        if action == "broadcast":
            futures = AxonCross.broadcast(
                _required(data, "controller_id"),
                _required(data, "func"),
                *(data.get("args") or []),
                kwargs=data.get("kwargs"),
                timeout=_to_seconds(data.get("timeout")),
                exclude=data.get("exclude") or (),
            )
            return await AxonCross._wait_all(futures, data.get("timeout"))
        if action == "emit":
            emitted = AxonCross.emit(
                _required(data, "type"),
                *(data.get("args") or []),
                exclude=data.get("exclude") or (),
            )
            return {"count": len(emitted)}
        raise ValueError(f"不认识的跨窗口请求: {action}")


def _required(data: Mapping[str, Any], key: str) -> Any:
    """取跨窗口请求里的必填字段；缺了就抛一个说得清的错误。"""
    try:
        return data[key]
    except KeyError:
        raise ValueError(f"跨窗口请求缺字段: {key}") from None


def _to_seconds(timeout_ms: float | None) -> float | None:
    return None if timeout_ms is None else max(timeout_ms, 0) / 1000.0
