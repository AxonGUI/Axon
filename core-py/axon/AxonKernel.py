"""与宿主无关的内核：控制器注册表 + 调用分发。

这里**不 import PySide6**——Qt 只出现在 ``AxonJSCallHandler``（QWebChannel 适配层）
和 ``hosts/qt``。内核需要宿主的两件事都通过构造参数注入：

* ``codec_probe(web_name) -> bool``：该窗口的 JS 是否声明支持压缩；
* ``schedule_flush()``：把「有待发回包」这件事投递到宿主的事件循环；
* ``send(items)``：把攒好的一批回包真正发出去。

pywebview 宿主以后直接复用这个内核，只需换掉这三个回调。
"""

from __future__ import annotations

import asyncio
import inspect
import os
import threading
import traceback
from collections import defaultdict
from concurrent.futures.thread import ThreadPoolExecutor
from typing import (
    TYPE_CHECKING,
    Any,
    Callable,
    Literal,
    Mapping,
    NotRequired,
    Optional,
    TypeVar,
    TypedDict,
    cast,
)

from .AxonCodec import decode as codec_decode
from .AxonCodec import encode as codec_encode

if TYPE_CHECKING:
    from .AxonGUI import AxonGUI

# 桥接协议版本（AxonEnv 通过 supports_protocol_version 暴露给前端）。
# 线格式（压缩标记怎么长）不变就不用加，变的是「方向表」：
# 初始版 = 1：call/get 的返回值两个方向都过 codec、reject 文案首行摘要。
PROTOCOL_VERSION = 1

WebName = str
ControllerId = str
ControllerPropName = str
CallId = str

T = TypeVar("T")


class ClassInfo(TypedDict):
    klass: type[object]
    shared: bool


controllerClassDict: dict[WebName, dict[ControllerId, ClassInfo]] = defaultdict(dict)
controllerDict: dict[WebName, dict[ControllerId, object]] = defaultdict(dict)
shared_controllers: dict[ControllerId, object] = {}
# 注册到 "*" 的实例（AxonEvent / AxonStore 这类全局对象）: 之后新建的窗口也要挂上
globalControllers: dict[ControllerId, object] = {}


def AxonControllerDecorator(
    web_name: WebName | list[WebName] = "*",
    id: Optional[ControllerId] = None,
    shared: bool = False,
) -> Callable[[type[T]], type[T]]:
    """把类注册成某个窗口（或所有窗口）的控制器。"""
    if isinstance(web_name, str):
        web_name = [web_name]

    def decorator(cls: type[T]) -> type[T]:
        controller_id = cls.__name__ if id is None else id
        for web_name_item in web_name:
            controllerClassDict[web_name_item][controller_id] = ClassInfo(
                klass=cls, shared=shared
            )
        return cls

    return decorator


class _AxonController:
    """``AxonController`` 的命名空间对象：既能当装饰器用，也挂注册表操作。"""

    if TYPE_CHECKING:  # 只给类型检查器看，运行期在模块底部绑定真实现
        auto_register: Callable[[AxonGUI], None]
        get: Callable[[WebName, ControllerId], object]
        get_attr: Callable[[WebName, ControllerId, ControllerPropName], Any]
        get_prop: Callable[
            [WebName, ControllerId, ControllerPropName], Callable[..., Any]
        ]
        set_prop: Callable[[WebName, ControllerId, ControllerPropName, Any], None]
        register: Callable[..., None]
        unregister: Callable[..., None]

    def __call__(
        self,
        web_name: WebName | list[WebName] = "*",
        id: Optional[ControllerId] = None,
        shared: bool = False,
    ) -> Callable[[type[T]], type[T]]:
        """注册类到 AxonController。

        :param web_name: 不填则注册到所有网页
        :param id: 不传则与类名一致
        :param shared: 网页间是否共享实例
        """
        return AxonControllerDecorator(web_name, id, shared)


AxonController = _AxonController()


def auto_register(web: AxonGUI) -> None:
    """给新窗口挂上该有的控制器实例（全局实例 + 类注册）。"""
    # 先挂全局实例（register 到 "*" 的）, 再让类注册的逐 web 实例覆盖同名 id
    for controller_id, controller in globalControllers.items():
        controllerDict[web.web_name][controller_id] = controller
    class_dict = controllerClassDict.get("*", {}) | controllerClassDict.get(
        web.web_name, {}
    )
    for controller_id, class_info in class_dict.items():
        if class_info["shared"]:
            controller = shared_controllers.get(controller_id)
            if controller is None:
                controller = class_info["klass"]()
                shared_controllers[controller_id] = controller
        else:
            controller = class_info["klass"]()
        controllerDict[web.web_name][controller_id] = controller


def get(web_name: WebName, controller_id: ControllerId) -> object:
    """取某个窗口下的控制器实例；没有就报错。"""
    controller = controllerDict[web_name].get(controller_id)
    if controller is None:
        raise RuntimeError(f"Controller {controller_id} of Web {web_name} not found")
    return controller


def _reject_payload(exc: BaseException) -> str:
    """把 Python 侧的异常转成前端能读的 reject 载荷：**一行摘要 + 完整 traceback**。

    前端只拿得到字符串（``returnReceiver`` 把它包成 ``AxonRemoteError``）。整段
    traceback 的第一行永远是 ``Traceback (most recent call last):``，真正有用的那行在
    最后，于是 ``e.message`` 里最关键的信息反而藏在末尾。现在把摘要提到第一行，
    JS 侧 ``message`` 取首行、``detail`` 留全文。
    """
    tb = traceback.format_exc()
    return f"{type(exc).__name__}: {exc}\n{tb}"


def get_attr(
    web_name: WebName, controller_id: ControllerId, prop: ControllerPropName
) -> Any:
    """取控制器上的任意属性（读属性用这个，值不一定是函数）。"""
    obj = get(web_name, controller_id)
    try:
        return getattr(obj, prop)
    except AttributeError:
        raise RuntimeError(
            f"Property {prop} of Controller {controller_id} of Web {web_name} not found"
        ) from None


def get_prop(
    web_name: WebName, controller_id: ControllerId, prop: ControllerPropName
) -> Callable[..., Any]:
    """取控制器上的一个可调用属性。"""
    value = get_attr(web_name, controller_id, prop)
    if not callable(value):
        raise RuntimeError(
            f"Property {prop} of Controller {controller_id} of Web {web_name} "
            "is not callable"
        )
    return cast(Callable[..., Any], value)


def set_prop(
    web_name: WebName,
    controller_id: ControllerId,
    prop: ControllerPropName,
    value: Any,
) -> None:
    """给控制器上的属性赋值。"""
    obj = get(web_name, controller_id)
    setattr(obj, prop, value)


def register(
    controller: object,
    web_name: WebName = "*",
    id: Optional[ControllerId] = None,
) -> None:
    """注册一个已经建好的实例（可以是全局对象）。

    多控制器进程（``AxonRemote.RemoteControllers``）自带
    ``__axon_controller_ids__`` 视图表，这里按表逐个登记，同一个进程只起一次。
    """
    linked = getattr(controller, "__axon_controller_ids__", None)
    if isinstance(linked, dict) and linked:
        for controller_id_, view in linked.items():
            _register_one(view, web_name, controller_id_)
        return
    _register_one(controller, web_name, id)


def _register_one(
    controller: object,
    web_name: WebName,
    id: Optional[ControllerId],
) -> None:
    controller_id = (
        id
        or getattr(controller, "__axon_controller_id__", None)
        or controller.__class__.__name__
    )
    if web_name == "*":
        globalControllers[controller_id] = controller
    controllerDict[web_name][controller_id] = controller
    if web_name == "*":
        # 注册到 "*" 也要立刻对已经创建的窗口生效, 否则运行期注册无效
        for opened_web in list(controllerDict.keys()):
            if opened_web != "*":
                controllerDict[opened_web][controller_id] = controller


def unregister(controller_id: ControllerId, web_name: WebName = "*") -> None:
    """取消注册。"""
    del controllerDict[web_name][controller_id]
    if web_name == "*":
        globalControllers.pop(controller_id, None)


# 运行期把这些函数挂到命名空间对象上（用 setattr 而不是赋值：类型上它们不是方法）
for _name, _func in (
    ("auto_register", auto_register),
    ("get", get),
    ("get_attr", get_attr),
    ("get_prop", get_prop),
    ("set_prop", set_prop),
    ("register", register),
    ("unregister", unregister),
):
    setattr(AxonController, _name, staticmethod(_func))  # pyright: ignore[reportArgumentType]
del _name, _func


class JSCallData(TypedDict):
    """JS 发来的一条调用（字段含义见文档「架构与消息流」）。

    ``call_id`` / ``web_name`` / ``controller_id`` / ``prop`` / ``args`` / ``type``
    在协议里是必填的：只有 ``kwargs`` 可以缺省（老版本前端不发它）。
    """

    call_id: CallId
    web_name: WebName
    controller_id: ControllerId
    prop: ControllerPropName
    args: list[Any]
    type: Literal["call", "set", "get"]
    kwargs: NotRequired[dict[str, Any]]


class JSBatchData(TypedDict):
    """JS 侧把同一轮事件循环里的多个调用攒成一条消息发来的形状。"""

    batch: list[JSCallData]


JSData = JSCallData | JSBatchData


controller_loop = asyncio.new_event_loop()
controller_loop_thread = threading.Thread(
    target=lambda: controller_loop.run_forever(), daemon=True
)
controller_loop_thread.start()
controller_sync_executor = ThreadPoolExecutor(max_workers=(os.cpu_count() or 1) + 4)


class Kernel:
    """控制器注册表之上的分发器；宿主只提供三个回调。"""

    def __init__(
        self,
        codec_probe: Callable[[WebName], bool],
        schedule_flush: Callable[[], None],
        send: Callable[[list[list[Any]]], None],
    ) -> None:
        self._codec_probe = codec_probe
        self._schedule_flush = schedule_flush
        self._send = send
        self._pending: list[list[Any]] = []
        self._pending_lock = threading.Lock()
        self._flush_scheduled = False

    def on_call(self, data: Mapping[str, Any]) -> None:
        # 攒批的消息是 {"batch": [...]}，单条就是调用本身
        batch = data.get("batch")
        if isinstance(batch, list):
            for item in batch:
                self.dispatch(cast(JSCallData, item))
            return
        self.dispatch(cast(JSCallData, data))

    def dispatch(self, data: JSCallData) -> None:
        call_id = data["call_id"]
        try:
            decoded = codec_decode(list(data["args"]))
            data["args"] = decoded if isinstance(decoded, list) else [decoded]
            kwargs = data.get("kwargs") or {}
            decoded_kwargs = codec_decode(kwargs)
            if isinstance(decoded_kwargs, dict):
                data["kwargs"] = decoded_kwargs

            # 进程外控制器（AxonRemote.RemoteController）：call/get/set 都走异步
            # 通道 —— 读属性也必须异步，否则会在 Qt 主线程上等一次子进程往返。
            controller = get(data["web_name"], data["controller_id"])
            if getattr(controller, "__axon_remote__", False):
                asyncio.run_coroutine_threadsafe(
                    self._remote_dispatch(controller, data), controller_loop
                )
                return

            if data["type"] == "set":
                set_prop(
                    data["web_name"],
                    data["controller_id"],
                    data["prop"],
                    data["args"][0] if data["args"] else None,
                )
                self.callback(call_id, "resolve", None)
                return

            if data["type"] == "get":
                # 读属性与调方法走同一条回程：JS 侧 returnReceiverDecoded 对**所有**
                # resolve 都做 decode，所以这里也必须 encode。否则 ①大属性值永远不压
                # ②属性值恰好是单键 {"__axon_gz": "<合法 base64>"} 时会被 JS 真解开，
                # 读到的就不是原来那个对象了。
                self.callback(
                    call_id,
                    "resolve",
                    self.outbound(
                        data["web_name"],
                        get_attr(
                            data["web_name"], data["controller_id"], data["prop"]
                        ),
                    ),
                )
                return

            prop = get_prop(
                data["web_name"], data["controller_id"], data["prop"]
            )

            if inspect.iscoroutinefunction(prop):
                asyncio.run_coroutine_threadsafe(
                    self.async_call(prop, data), controller_loop
                )
            else:
                controller_sync_executor.submit(self.sync_call, prop, data)
        except Exception as exc:
            self.callback(call_id, "reject", _reject_payload(exc))

    async def _remote_dispatch(self, controller: object, data: JSCallData) -> None:
        """进程外控制器的执行路径：call / get / set 都在 controller_loop 上 await。"""
        call_id = data["call_id"]
        from .AxonRemote import RemoteController  # 局部导入：避免插件未用时加载

        remote = cast(RemoteController, controller)
        try:
            if data["type"] == "call":
                value = await remote.invoke(
                    data["prop"], *data["args"], **(data.get("kwargs") or {})
                )
                self.callback(call_id, "resolve", self.outbound(data["web_name"], value))
            elif data["type"] == "get":
                value = await remote.get_attr_async(data["prop"])
                self.callback(call_id, "resolve", self.outbound(data["web_name"], value))
            else:
                await remote.set_prop_async(
                    data["prop"], data["args"][0] if data["args"] else None
                )
                self.callback(call_id, "resolve", None)
        except Exception as exc:
            self.callback(call_id, "reject", _reject_payload(exc))

    def callback(
        self,
        call_id: CallId,
        state: Literal["resolve", "reject"],
        _return: Any,
    ) -> None:
        """把结果排进队列，下一轮事件循环一次性发出去（可能是批量消息）。"""
        with self._pending_lock:
            self._pending.append([call_id, state, _return])
            schedule = not self._flush_scheduled
            self._flush_scheduled = True
        if schedule:
            # 从任意线程（worker / asyncio loop）都能安全地投递到宿主事件循环
            self._schedule_flush()

    def flush(self) -> None:
        """宿主事件循环里调用：把攒下的回包交给 ``send``。"""
        with self._pending_lock:
            self._flush_scheduled = False
            if not self._pending:
                return
            items = self._pending
            self._pending = []
        self._send(items)

    def outbound(self, web_name: WebName, value: Any) -> Any:
        """出站值的**唯一**出口：所有 ``resolve`` 都从这里过。

        前端 ``returnReceiverDecoded`` 对每一个 resolve 都做 decode，所以「编码」必须与
        它成对；把编码收在这一个函数里，新增 ``type``（call / get / set …）时只要走
        ``outbound`` 就不会漏 —— 5.8.5 漏的正是 ``get`` 分支自己发值。

        JS 声明支持压缩时才压（老前端收到压缩块会不认得）。
        """
        if not self._codec_probe(web_name):
            return value
        return codec_encode(value)

    async def async_call(self, func: Callable[..., Any], data: JSCallData) -> None:
        """跑一个 ``async def`` 控制器方法（在 controller_loop 里）。"""
        try:
            _return = await func(*data.get("args") or [], **(data.get("kwargs") or {}))
            self.callback(
                data["call_id"], "resolve", self.outbound(data["web_name"], _return)
            )
        except Exception as exc:
            self.callback(data["call_id"], "reject", _reject_payload(exc))

    def sync_call(self, func: Callable[..., Any], data: JSCallData) -> None:
        """跑一个普通方法（在线程池里，别让 UI 线程卡住）。"""
        try:
            _return = func(*data.get("args") or [], **(data.get("kwargs") or {}))
            self.callback(
                data["call_id"], "resolve", self.outbound(data["web_name"], _return)
            )
        except Exception as exc:
            self.callback(data["call_id"], "reject", _reject_payload(exc))
