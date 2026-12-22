"""跨窗口调用入口（宿主无关）。

JS 的跨窗口请求（``AxonCross``）都落到这里的 ``AxonCrossCallHandler`` 控制器，
再转给 ``AxonCross`` 的窗口与广播实现。宿主只需要像普通控制器一样分发它。
"""

from __future__ import annotations

from typing import Any, Literal, Mapping, TypedDict

from .AxonKernel import AxonController, ControllerId, ControllerPropName, WebName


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
