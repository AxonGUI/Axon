"""pywebview 宿主（Step 2 / S4c-2）。

与 Qt 宿主的差别：

- **没有 QWebChannel**：前端用 `PyWebviewTransport`，上行一条 JSON，下行靠
  `evaluate_js("window.__axonSignal(kind, json)")` 推；
- **没有同步能力**：`caps` 里没有 `sync`，前端所有调用都是 Promise；
- **窗口 API 是 pywebview 的**：`create_window` / `destroy_window` 等。

`webview` 延迟导入：没装这个包时 `import axon.hosts.pywebview` 仍然成立，
`tests/test_pywebview_host.py` 也就只测分派逻辑，不需要 GTK。
"""

from __future__ import annotations

import inspect
import json
import os
import threading
import time
import traceback
import uuid
from typing import TYPE_CHECKING, Any, Callable, cast

from ...AxonCodec import decode as codec_decode
from ...AxonCodec import encode as codec_encode

if TYPE_CHECKING:
    from ..host import EventCallback

# 与设计文档 caps 矩阵的 pywebview 列一致：没有 sync、没有 scheme.range。
# window.frameless 用 pywebview 原生参数实现（frameless + easy_drag 整窗拖动）。
_PYWEBVIEW_CAPS = frozenset(
    {
        "asset",
        "codec",
        "window.control",
        "window.multi",
        "window.screens",
        "window.frameless",
    }
)


# ---- 本机资产服务 ----
# pywebview 没有自定义 URL scheme（Qt 的 axon://asset 用不了），把资产挂到 127.0.0.1
# 的临时端口上，前端拿到的仍是普通 http 地址（<img src> / fetch 都直接可用）。
_asset_server: Any = None
_asset_base: str = ""


def _ensure_asset_server() -> str:
    global _asset_server, _asset_base
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from ... import AxonAsset

    if _asset_server is not None:
        return _asset_base

    class _AssetHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler 约定
            prefix = "/__axon_asset/"
            if not self.path.startswith(prefix):
                self.send_error(404)
                return
            token = self.path[len(prefix) :].split("/", 1)[0]
            got = AxonAsset.read(token)
            if got is None:
                self.send_error(404)
                return
            data, mime = got
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args: object) -> None:  # 不刷屏
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), _AssetHandler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    _asset_server = server
    _asset_base = f"http://127.0.0.1:{server.server_address[1]}"
    AxonAsset.set_url_factory(lambda token, name: f"{_asset_base}/__axon_asset/{token}/{name}")
    return _asset_base


# 当前线程在不在 pywebview 的 api 调用里（关窗要等回包，见 PyWebviewHost._close_window）。
# bridge 的 axon_handle 打标、host 的 window_control 读，两者同线程、分属两个类。
_API_CALL = threading.local()


class AxonBridge:
    """挂在 `js_api` 上的对象：`window.pywebview.api.axon_handle(json)`。"""

    def __init__(
        self,
        controllers: dict[str, object],
        push: Callable[[str, str, str], None],
        web_name: str,
        windows_provider: Callable[[], list[str]] | None = None,
        caps: frozenset[str] = frozenset(),
    ) -> None:
        self._controllers = controllers
        self._windows_provider: Callable[[], list[str]] = windows_provider or (lambda: [web_name])
        self._push = push
        self._web_name = web_name
        self._caps = caps
        self._window: Any = None
        self.web: Any = None
        self._pending: dict[str, dict[str, Any]] = {}
        # 跨窗口：同一宿主里的其他 bridge（AxonCross 的 call/broadcast/emit 落到这里）
        self.peers: dict[str, AxonBridge] = {}
        self._lock = threading.Lock()
        self.stats: dict[str, bool] = {"in_compressed": False, "out_compressed": False}

    def attach_window(self, window: Any) -> None:
        """宿主把窗口交给 bridge：Python → JS 调用要用 `evaluate_js`。"""
        self._window = window

    def axon_env(self) -> dict[str, Any]:
        """前端在 connect 阶段问一次宿主环境（caps 只能从后端拿）。"""
        return {
            "web_name": self._web_name,
            "host": "pywebview",
            "protocol_version": 2,
            "caps": sorted(self._caps),
            "supports_codec": True,
            "supports_codec_ret": True,
        }

    def axon_return(self, raw: str) -> str:
        """JS 侧 `PyWebviewTransport` 的回程：`window.pywebview.api.axon_return(json)`。"""
        try:
            payload = json.loads(raw)
        except (TypeError, ValueError):
            return "{}"
        if isinstance(payload, dict):
            call_id = str(payload.get("call_id") or "")
            state = payload.get("state", "resolve")
            data = payload.get("data")
        elif isinstance(payload, list) and len(payload) == 3:
            call_id, state, data = payload
        else:
            return "{}"
        call_id = str(call_id or "")
        with self._lock:
            entry = self._pending.pop(call_id, None)
        if entry is not None:
            entry["state"] = state
            entry["data"] = data
            entry["event"].set()
            return "{}"
        # 不是 bridge 发的（内核 AxonCall / store 推给前端）：交给 callFutures。
        from ...AxonPYCall import return_receiver  # 局部导入：避免循环依赖

        return_receiver({"call_id": call_id, "state": state, "data": data})
        return "{}"

    def call_js(
        self,
        controller_id: str,
        prop: str,
        args: tuple[Any, ...] | list[Any] = (),
        kind: str = "call",
        timeout: float = 10.0,
    ) -> Any:
        """Python → JS 调用：`evaluate_js` 送 `__axonInbound`，等 `axon_return` 回程。"""
        if self._window is None:
            raise RuntimeError("AxonBridge 还没有 attach_window，不能调用 JS")
        call_id = uuid.uuid4().hex
        entry: dict[str, Any] = {"state": None, "data": None, "event": threading.Event()}
        with self._lock:
            self._pending[call_id] = entry
        payload = {
            "call_id": call_id,
            "controller_id": controller_id,
            "prop": prop,
            "args": list(args),
            "kwargs": {},
            "type": kind,
        }
        script = "window.__axonInbound(" + json.dumps(json.dumps(payload)) + ")"
        try:
            self._window.evaluate_js(script)
        except Exception as exc:  # noqa: BLE001 - 把 JS 侧错误带出来
            with self._lock:
                self._pending.pop(call_id, None)
            raise RuntimeError(f"evaluate_js 失败: {exc}") from exc
        if not entry["event"].wait(timeout):
            with self._lock:
                self._pending.pop(call_id, None)
            probe = ""
            try:
                probe = str(
                    self._window.evaluate_js(
                        "JSON.stringify([typeof window.__axonInbound, window.__axonInboundError || null, window.__axonInboundCalls || 0, window.__axonSmokeResult || null, typeof (window.pywebview && window.pywebview.api && window.pywebview.api.axon_return)])"
                    )
                )
            except Exception:  # noqa: BLE001
                pass
            raise TimeoutError(f"JS 没有在 {timeout}s 内回包; probe={probe}")
        if entry["state"] == "reject":
            raise RuntimeError(str(entry["data"]))
        return entry["data"]

    def axon_handle(self, raw: str) -> str:
        """pywebview 的 api 调用入口。

        立刻返回 "{}"（pywebview 的 Promise 只表示「api 被调用了」），真正的
        结果从 `__axonSignal("reply", …)` 推回去——和 Qt 的「Slot 返回布尔、
        结果走信号」同构。
        """
        try:
            request = json.loads(raw)
        except (TypeError, ValueError):
            return "{}"
        _API_CALL.in_call = True
        try:
            reply = self.handle_request(request)
        finally:
            _API_CALL.in_call = False
        if reply is not None:
            self._push(self._web_name, "reply", reply)
        return "{}"

    def handle_request(self, request: dict[str, Any]) -> str | None:
        """分派一条请求，返回 `[call_id, "resolve"|"reject", data]` 的 JSON。

        控制器方法是 `async def` 时返回 None：协程在 `AxonKernel.controller_loop`
        上跑，结果出来后再推回（同步等会卡住宿主线程）。
        """
        batch = request.get("batch")
        if isinstance(batch, list):
            # 前端的「同 tick 合并」：一条载荷里多条调用，回一条 replyBatch。
            # 其中 async 方法拿不到同步结果：先把它单条推回，批里只放同步的那些。
            sync_replies = []
            for sub in batch:
                if not isinstance(sub, dict):
                    continue
                reply = self.handle_request(sub)
                if reply is not None:
                    # 批回包是「三元组的数组」：[[call_id, state, data], ...]
                    sync_replies.append(json.loads(reply))
            return json.dumps(sync_replies, ensure_ascii=False)
        if request.get("controller_id") == "AxonEnv":
            # 数据化宿主的 AxonEnv 不是 QObject：codec/ready 由前端显式发过来。
            prop = str(request.get("prop") or "")
            args = request.get("args") or []
            if prop == "codec" and self.web is not None:
                self.web._js_codec = bool(args[0]) if args else True
            elif prop == "ready":
                if self.web is not None:
                    self.web._js_codec = True
                    self.web._js_ready = True
                # 与 Qt 一样：延后一轮再派发，让前端把监听器注册完。
                # 走内核事件循环（和控制器方法同一条线程），避免在 Timer 线程
                # 里 evaluate_js 等回包时和 GUI 线程互相卡住。
                import asyncio

                from axon.AxonKernel import controller_loop

                async def _emit_load_finished() -> None:
                    await asyncio.sleep(0.05)
                    # 直接让页面里的 AxonEvent 派发：pywebview 没有 QWebChannel 的
                    # AxonEvent QObject，走 AxonCall 反而要多一次无意义的往返。
                    window = self._window
                    if window is None:
                        return
                    try:
                        window.evaluate_js(
                            "window.AxonLib && window.AxonLib.AxonEvent"
                            " && window.AxonLib.AxonEvent.dispatchEvent('loadFinished')"
                        )
                    except Exception as exc:  # noqa: BLE001 - 诊断用
                        print("[pw] loadFinished 派发失败:", repr(exc), flush=True)

                asyncio.run_coroutine_threadsafe(_emit_load_finished(), controller_loop)
            return json.dumps([request.get("call_id"), "resolve", None])
        call_id = request.get("call_id")
        try:
            value = self._dispatch(request)
            if inspect.isawaitable(value):
                self._schedule_awaitable(call_id, value)
                return None
            encoded = codec_encode(value)
            if encoded is not value:
                self.stats["out_compressed"] = True
            payload: list[Any] = [call_id, "resolve", encoded]
        except Exception as exc:  # noqa: BLE001 - 任何异常都要变成 reject 回包
            payload = [call_id, "reject", self._reject_payload(exc)]
        return json.dumps(payload, ensure_ascii=False)

    def _schedule_awaitable(self, call_id: Any, awaitable: Any) -> None:
        """把 async 控制器方法丢到内核事件循环，完成后按普通回包推回。"""
        import asyncio

        from axon.AxonKernel import controller_loop

        def done(fut: Any) -> None:
            try:
                payload: list[Any] = [call_id, "resolve", codec_encode(fut.result())]
            except Exception as exc:  # noqa: BLE001 - 与同步路径一致
                payload = [call_id, "reject", self._reject_payload(exc)]
            self._push(self._web_name, "reply", json.dumps(payload, ensure_ascii=False))

        asyncio.run_coroutine_threadsafe(awaitable, controller_loop).add_done_callback(done)

    def _dispatch(self, request: dict[str, Any]) -> Any:
        name = str(request.get("controller_id") or "")
        if name == "AxonCrossCallHandler":
            payload = request.get("args") or [{}]
            data = payload[0] if isinstance(payload, list) and payload else {}
            action = data.get("action") if isinstance(data, dict) else None
            if action == "windows":
                return list(self._windows_provider())
            if action == "call":
                target_web = str(data.get("web_name") or self._web_name)
                peer = self._cross_peer(target_web)
                return self._cross_dispatch(target_web, peer, data)
            if action == "broadcast":
                exclude = self._cross_exclude(data.get("exclude"))
                results = []
                for web, peer in self._cross_targets():
                    if web in exclude:
                        continue
                    try:
                        results.append(
                            {
                                "web": web,
                                "ok": True,
                                "value": self._cross_dispatch(web, peer, data),
                            }
                        )
                    except Exception as exc:  # noqa: BLE001 - 单窗口失败不影响其他窗口
                        results.append(
                            {
                                "web": web,
                                "ok": False,
                                "error": f"{type(exc).__name__}: {exc}",
                            }
                        )
                return results
            if action == "emit":
                exclude = self._cross_exclude(data.get("exclude"))
                event_args = [data.get("type"), *(data.get("args") or [])]
                count = 0
                for web, peer in self._cross_targets():
                    if web in exclude or not self._cross_ready(peer):
                        continue
                    try:
                        peer._dispatch(
                            {
                                "controller_id": "AxonEvent",
                                "prop": "dispatchEvent",
                                "type": "call",
                                "args": event_args,
                            }
                        )
                        count += 1
                    except Exception:  # noqa: BLE001 - 单个窗口失败不影响其他窗口
                        continue
                return {"count": count}
            raise LookupError(f"AxonCross 的 {action} 还没有在 pywebview 宿主实现")
        controller = self._controllers.get(name)
        if controller is None:
            # 内核在运行期还会注册控制器（如 AxonStore 的 PYAxonStoreSyncManager、
            # JS 侧登记的控制器），宿主自己的表只覆盖静态注册的那些。
            from axon import AxonKernel

            try:
                controller = AxonKernel.get(self._web_name, name)
            except Exception:  # noqa: BLE001 - 真的没有
                controller = None
        if controller is None:
            raise LookupError(f"Controller {name} not found")
        prop = str(request.get("prop") or "")
        kind = request.get("type")
        args = request.get("args") or []
        kwargs = request.get("kwargs") or {}
        if args or kwargs:
            if self._contains_gz(args) or self._contains_gz(kwargs):
                self.stats["in_compressed"] = True
            args = codec_decode(args)
            kwargs = codec_decode(kwargs)
        # 进程外控制器：属性读写也必须异步（getattr 只会拿到 invoke 的包装函数）。
        if getattr(controller, "__axon_remote__", False):
            from ...AxonRemote import RemoteView

            remote = cast(RemoteView, controller)
            if kind == "set":
                return remote.set_prop_async(prop, args[0] if args else None)
            if kind == "get":
                return remote.get_attr_async(prop)
            return remote.invoke(prop, *args, **kwargs)
        if kind == "set":
            setattr(controller, prop, args[0] if args else None)
            return None
        try:
            if kind == "get":
                return getattr(controller, prop)
            method = getattr(controller, prop)
        except AttributeError:
            raise RuntimeError(f"Property {prop} not found") from None
        return method(*args, **kwargs)

    def _cross_targets(self) -> list[tuple[str, "AxonBridge"]]:
        """当前活着的窗口（含自己）：broadcast / emit 默认也落回发送方。"""
        out: list[tuple[str, "AxonBridge"]] = []
        for web in self._windows_provider():
            if web == self._web_name:
                out.append((web, self))
                continue
            peer = self.peers.get(web)
            if peer is not None:
                out.append((web, peer))
        return out

    @staticmethod
    def _cross_exclude(raw: Any) -> set[str]:
        if not raw:
            return set()
        if isinstance(raw, str):
            return {raw}
        return {str(item) for item in raw}

    @staticmethod
    def _cross_ready(peer: "AxonBridge") -> bool:
        return bool(getattr(getattr(peer, "web", None), "_js_ready", False))

    def _cross_peer(self, target_web: str) -> "AxonBridge":
        """按窗口名找对端 bridge；不存在报 not found（三宿主同文）。"""
        if target_web == self._web_name:
            return self
        peer = self.peers.get(target_web)
        if peer is None:
            from ...AxonError import AxonNotConnectedError, window_not_found_message

            raise AxonNotConnectedError(window_not_found_message(target_web))
        return peer

    def _cross_dispatch(
        self, target_web: str, peer: "AxonBridge", data: dict[str, Any]
    ) -> Any:
        """把一次跨窗口调用落到目标 bridge；目标未就绪立即失败（不等超时）。"""
        if not self._cross_ready(peer):
            from ...AxonError import AxonWindowNotReadyError, window_not_ready_message

            raise AxonWindowNotReadyError(window_not_ready_message(target_web))
        return peer.dispatch_cross(data)

    def dispatch_cross(self, payload: dict[str, Any]) -> Any:
        """AxonCross 的 call：在目标窗口的 bridge 上执行同一条请求。"""
        return self._dispatch(
            {
                "controller_id": payload.get("controller_id"),
                "prop": payload.get("func"),
                "type": "call",
                "args": payload.get("args") or [],
                "kwargs": payload.get("kwargs") or {},
            }
        )

    @staticmethod
    def _contains_gz(value: Any) -> bool:
        """入站参数里是否真的带了压缩块（数组元素也会被逐项压缩）。"""
        if isinstance(value, dict):
            if "__axon_gz" in value:
                return True
            return any(AxonBridge._contains_gz(item) for item in value.values())
        if isinstance(value, list):
            return any(AxonBridge._contains_gz(item) for item in value)
        return False

    @staticmethod
    def _reject_payload(exc: BaseException) -> str:
        tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        return f"{type(exc).__name__}: {exc}\n{tb}"


class _PywebviewChannel:
    """`web.get_channel(...)` 的最小实现：`onCallSignal.emit(data)` → 桥的 `__axonInbound`。"""

    def __init__(self, emit: Callable[[dict[str, Any]], None]) -> None:
        self.onCallSignal = self
        self.hasControllerSignal = self
        self._emit = emit

    def emit(self, data: dict[str, Any]) -> None:
        self._emit(data)


class PywebviewWeb:
    """内核眼里的「一个窗口」：只实现 AxonGUI 用到的三个成员。

    `AxonCall.call(web_name, …)` / store 同步 / Python → JS 都走 `get_channel`
    与 `call_js`，因此不需要把 pywebview 窗口伪造成 QWebEngineView。
    """

    def __init__(self, bridge: AxonBridge) -> None:
        self._bridge = bridge
        self._js_codec = False
        # 页面完成 AxonInit()（AxonEnv.ready 到达宿主）后才置 True
        self._js_ready = False
        self._channels: dict[str, Any] = {
            "AxonPYCall": _PywebviewChannel(self._send_call)
        }

    def get_channel(self, name: str) -> Any:
        return self._channels.get(name)

    def _send_call(self, data: dict[str, Any]) -> None:
        payload = dict(data)
        payload.setdefault("kwargs", {})
        script = "window.__axonInbound(" + json.dumps(json.dumps(payload)) + ")"
        window = self._bridge._window
        if window is None:
            return
        try:
            window.evaluate_js(script)
        except Exception:  # noqa: BLE001 - 窗口已关
            return

    def call_js(self, *args: Any, **kwargs: Any) -> Any:
        return self._bridge.call_js(*args, **kwargs)


class _WindowTrack:
    """壳原语需要的窗口状态（pywebview 的 Window 没有可读的 visible/minimized 等属性）。

    - ``visible``/``minimized``/``maximized``/``fullscreen`` 由 pywebview 的窗口事件
      （shown/minimized/maximized/restored）与宿主自己的 window_control 维护；
      ``shown`` 之前 ``visible`` 是 ``None``（还没显示过，不拿 False 冒充）。
    - ``guard``/``allowed`` 是关闭守卫：有守卫时关闭请求被拦下，先发
      ``windowCloseRequested``，网页调 ``confirm_close`` 才放行。
    - ``queued`` 是 ``webview.start()`` 之前的窗口控制调用：pywebview 的窗口方法
      要等 shown 之后才可用（``_shown_call`` 会等 20s 抛错），所以先排队、shown 后补。
    """

    __slots__ = (
        "visible",
        "minimized",
        "maximized",
        "fullscreen",
        "guard",
        "allowed",
        "shown",
        "queued",
        "geom",
        "closing",
    )

    def __init__(self) -> None:
        self.visible: bool | None = None
        self.minimized = False
        self.maximized = False
        self.fullscreen = False
        self.guard = False
        self.allowed = False
        self.shown = False
        self.queued: list[tuple[str, dict[str, Any]]] = []
        self.geom: dict[str, int] = {"x": 0, "y": 0, "width": 800, "height": 600}
        # 窗口正在关（closing 已放行 / 我们调了 destroy）：此后不再往这个窗口推 JS 信号
        self.closing = False


def _native_window_flags(window: Any) -> dict[str, bool] | None:
    """GTK 上从 Gdk 窗口状态读回 minimized/maximized/fullscreen（事件之外的复核）。

    其他后端没有不依赖平台绑定的读回入口，返回 ``None``（用事件 + 控制操作跟踪的值）。
    """
    native = getattr(window, "native", None)
    get_window = getattr(native, "get_window", None)
    if not callable(get_window):
        return None
    try:
        from gi.repository import Gdk  # pyright: ignore[reportMissingImports]
        win = get_window()
        get_state = getattr(win, "get_state", None)
        if not callable(get_state):
            return None
        state = get_state()
        return {
            "minimized": bool(state & Gdk.WindowState.ICONIFIED),
            "maximized": bool(state & Gdk.WindowState.MAXIMIZED),
            "fullscreen": bool(state & Gdk.WindowState.FULLSCREEN),
        }
    except Exception:  # noqa: BLE001 - 非 GTK 后端 / 窗口还没建出来
        return None


class PyWebviewHost:
    """`AxonHost` 的 pywebview 实现（MVP：开窗 + 调用分派）。"""

    name = "pywebview"

    def __init__(self) -> None:
        self._windows: dict[str, Any] = {}
        self._bridges: dict[str, Any] = {}
        # 最近一次打开的结果：pywebview 没有 loadFinished(bool)，
        # 用「打开前探一次 URL」+「loaded 事件」两段拼出可诊断的结果。
        self._last_load: dict[str, dict[str, object]] = {}
        self._controllers: dict[str, object] = {}
        self._listeners: dict[str, list[EventCallback]] = {}
        self._started = False
        # 壳原语：每窗口的跟踪状态 + windowState 的 60ms 合并
        self._tracks: dict[str, _WindowTrack] = {}
        self._state_lock = threading.Lock()
        self._state_pending: set[str] = set()
        # webview.start() 的调用线程 = UI 线程（run_on_ui 判定用）
        self._ui_thread: threading.Thread | None = None

    def caps(self) -> frozenset[str]:
        return _PYWEBVIEW_CAPS

    def register_controller(
        self,
        controller: object,
        web_name: str = "*",
        id: str | None = None,
    ) -> None:
        from ... import AxonKernel

        AxonKernel.register(controller, web_name, id)
        if web_name != "*":
            # 按窗口归属的控制器不进 host 级表：它在 AxonKernel.controllerDict
            # 里，由 AxonBridge._dispatch 的 kernel 兜底按 web_name 找到。
            return
        linked = getattr(controller, "__axon_controller_ids__", None)
        if isinstance(linked, dict) and linked:
            for cid, view in linked.items():
                self._controllers[cid] = view
            return
        self._controllers[
            id
            or getattr(controller, "__axon_controller_id__", None)
            or type(controller).__name__
        ] = controller

    def set_drag_regions(self, name: str, regions: Any) -> None:
        from ...AxonError import AxonCapabilityError

        raise AxonCapabilityError(
            "pywebview 不支持 set_drag_regions；caps 里没有 window.drag（壳用 enableFallback 手动拖）"
        )

    def popup_menu(self, name: str, spec: dict[str, Any], request_id: str) -> None:
        from ...AxonError import AxonCapabilityError

        raise AxonCapabilityError(
            "pywebview 不支持 popup_menu；caps 里没有 window.menu"
        )

    def close_menu(self, name: str) -> None:
        from ...AxonError import AxonCapabilityError

        raise AxonCapabilityError(
            "pywebview 不支持 close_menu；caps 里没有 window.menu"
        )

    def open_window(self, name: str, url: str, options: Any = None) -> Any:
        import webview  # pyright: ignore[reportMissingImports]  # 可选依赖，延迟导入

        _ensure_asset_server()

        from ... import AxonKernel

        class _NamedWeb:
            web_name = name

        # 与 Qt 宿主一样：按类注册表实例化本窗口的控制器（含 PYAxonStoreSyncManager 等）
        AxonKernel.auto_register(_NamedWeb())
        self._controllers.update(AxonKernel.controllerDict.get(name, {}))
        bridge = AxonBridge(
            self._controllers,
            self._push,
            name,
            lambda: list(self._windows),
            caps=self.caps(),
        )
        opts = options if isinstance(options, dict) else {}
        track = _WindowTrack()
        create_kwargs: dict[str, Any] = dict(
            title=str(opts.get("title") or name),
            url=url,
            js_api=bridge,
            frameless=bool(opts.get("frameless", False)),
            easy_drag=bool(opts.get("frameless", False)),
        )
        size = opts.get("size")
        if isinstance(size, (list, tuple)) and len(size) == 2:
            create_kwargs["width"] = int(size[0])
            create_kwargs["height"] = int(size[1])
        min_size = opts.get("min_size")
        if isinstance(min_size, (list, tuple)) and len(min_size) == 2:
            create_kwargs["min_size"] = (int(min_size[0]), int(min_size[1]))
        if "resizable" in opts:
            create_kwargs["resizable"] = bool(opts["resizable"])
        for key in ("x", "y"):
            if isinstance(opts.get(key), (int, float)):
                create_kwargs[key] = int(opts[key])
        track.geom = {
            "x": int(create_kwargs.get("x", 0)),
            "y": int(create_kwargs.get("y", 0)),
            "width": int(create_kwargs.get("width", 800)),
            "height": int(create_kwargs.get("height", 600)),
        }
        window = webview.create_window(**create_kwargs)
        bridge.attach_window(window)
        self._windows[name] = window
        self._tracks[name] = track
        reachable = self._probe(url)
        self._last_load[name] = {"ok": None if reachable else False, "url": url}
        self._wire_window_events(name, window)
        self._bridges[name] = bridge
        from ...AxonWindows import register as _register_window

        shim = PywebviewWeb(bridge)
        bridge.web = shim
        _register_window(name, shim)
        for peer in self._bridges.values():
            peer.peers = {k: b for k, b in self._bridges.items() if k != peer._web_name}
        return window

    def _wire_window_events(self, name: str, window: Any) -> None:
        """把 pywebview 的窗口事件接到壳的宿主事件（windowState 等）。

        没有事件对象（测试里的假窗口）就跳过——回调本身就是可选的。
        """
        events = getattr(window, "events", None)
        if events is None:
            return

        def hook(event_name: str, callback: Callable[..., Any]) -> None:
            event = getattr(events, event_name, None)
            if event is None:
                return
            try:
                event += callback
            except Exception:  # noqa: BLE001 - 事件对象形状不对时不挡开窗
                pass

        hook("loaded", lambda: self._on_loaded(name))
        hook("shown", lambda: self._on_shown(name))
        hook("minimized", lambda: self._on_minimized(name))
        hook("maximized", lambda: self._on_maximized(name))
        hook("restored", lambda: self._on_restored(name))
        hook("resized", lambda *args: self._schedule_state(name))
        hook("moved", lambda *args: self._schedule_state(name))
        hook("closing", lambda: self._on_closing(name))
        hook("closed", lambda: self._on_closed(name))

    def _window(self, name: str) -> Any:
        window = self._windows.get(name)
        if window is None:
            from ...AxonError import AxonNotConnectedError

            raise AxonNotConnectedError(f"窗口不存在: {name}")
        return window

    def _track(self, name: str) -> _WindowTrack:
        track = self._tracks.get(name)
        if track is None:
            track = _WindowTrack()
            self._tracks[name] = track
        return track

    # ---------------------------------------------------------------- 事件派发
    def _dispatch(self, event: str, payload: dict[str, Any]) -> None:
        """调用 ``host.on(event, cb)`` 登记的回调（监听器异常不影响别的事件）。"""
        for cb in list(self._listeners.get(event, [])):
            try:
                cb(payload)
            except Exception:  # noqa: BLE001
                pass

    def _dispatch_async(self, event: str, payload: dict[str, Any]) -> None:
        """从 GTK 主线程派发事件要另起线程：主线程里 evaluate_js 会等自己而死锁。"""
        threading.Thread(
            target=self._dispatch, args=(event, payload), daemon=True
        ).start()

    def _schedule_state(self, name: str) -> None:
        """windowState 事件 60ms 合并后派发（与 Qt 宿主同口径）。"""
        with self._state_lock:
            if name in self._state_pending:
                return
            self._state_pending.add(name)

        def flush() -> None:
            with self._state_lock:
                self._state_pending.discard(name)
            if name not in self._windows:
                return
            try:
                state = self.window_state(name)
            except Exception:  # noqa: BLE001 - 窗口刚好关掉
                return
            self._dispatch("windowState", {"webName": name, "state": state})

        timer = threading.Timer(0.06, flush)
        timer.daemon = True
        timer.start()

    def _on_shown(self, name: str) -> None:
        track = self._tracks.get(name)
        if track is None:
            return
        track.shown = True
        track.visible = True
        queued, track.queued = track.queued, []
        for op, kwargs in queued:
            try:
                self.window_control(name, op, **kwargs)
            except Exception:  # noqa: BLE001 - 排队操作失败不挡窗口已显示
                pass
        self._schedule_state(name)

    def _on_minimized(self, name: str) -> None:
        track = self._track(name)
        track.minimized = True
        self._schedule_state(name)

    def _on_maximized(self, name: str) -> None:
        track = self._track(name)
        track.maximized = True
        track.minimized = False
        self._schedule_state(name)

    def _on_restored(self, name: str) -> None:
        track = self._track(name)
        window = self._windows.get(name)
        flags = _native_window_flags(window) if window is not None else None
        if flags is not None:
            track.minimized = flags["minimized"]
            track.maximized = flags["maximized"]
            track.fullscreen = flags["fullscreen"]
        else:
            # Windows: restore() 把窗口设回 Normal；macOS: restore()=deminiaturize。
            track.minimized = False
            track.maximized = False
        self._schedule_state(name)

    def _close_window(self, name: str, window: Any, track: _WindowTrack) -> None:
        """放行关闭后销毁窗口。

        pywebview 的 ``js_bridge_call`` 在自己的线程里跑完 api 函数后，还要
        ``window.evaluate_js(...)`` 回一次 Promise 结果。我们若在 api 调用
        （``axon_handle``）里同步 ``window.destroy()``，GTK 主循环会先处理销毁
        那个 idle（最后一个窗口一关 GApplication 就退出），回包的 evaluate_js
        就永远等不到回调、线程永久阻塞（非 daemon，进程也退不掉）。
        所以在 api 线程里延后销毁：等前端 ``api.axon_handle`` 的 Promise settle
        （JS 侧把次数记在 ``window.__axonHandleReplies``）后再 destroy。
        """
        track.closing = True
        if not getattr(_API_CALL, "in_call", False):
            try:
                window.destroy()
            except Exception:  # noqa: BLE001 - 窗口已经没了
                pass
            return

        def _late_destroy() -> None:
            deadline = time.time() + 3.0
            try:
                baseline = window.evaluate_js("window.__axonHandleReplies || 0")
                baseline = int(baseline) if isinstance(baseline, (int, float)) else 0
                while time.time() < deadline:
                    got = window.evaluate_js("window.__axonHandleReplies || 0")
                    if isinstance(got, (int, float)) and int(got) > baseline:
                        break
                    time.sleep(0.01)
            except Exception:  # noqa: BLE001 - 窗口已经没了/主循环 уже退出
                pass
            try:
                window.destroy()
            except Exception:  # noqa: BLE001 - 窗口已经没了
                pass

        threading.Thread(target=_late_destroy, daemon=True).start()

    def _on_closing(self, name: str) -> bool | None:
        """窗口要关了（pywebview ``closing``）：有守卫就拦下并发 windowCloseRequested。

        返回 ``False`` 取消关闭（pywebview ``Event.set`` 的约定）；``None`` 放行。
        """
        track = self._tracks.get(name)
        if track is None:
            return None
        if not track.guard or track.allowed:
            # 放行关闭：后面 pywebview 会真的 destroy，别再往这个窗口推 JS 信号
            track.closing = True
            return None
        # 这个回调在 GTK 主线程（closing 是 should_lock 事件）里跑：
        # 不能直接同步发事件（evaluate_js 会等主循环 → 死锁）。
        self._dispatch_async("windowCloseRequested", {"webName": name})
        return False

    def _on_closed(self, name: str) -> None:
        if name not in self._windows and name not in self._tracks:
            return
        self._forget_window(name)

    def _forget_window(self, name: str) -> None:
        """窗口真的关了：摘掉注册表、了结在飞调用、发 windowClosed。"""
        self._windows.pop(name, None)
        self._tracks.pop(name, None)
        self._bridges.pop(name, None)
        from ...AxonError import AxonNotConnectedError
        from ...AxonPYCall import fail_pending_for
        from ...AxonWindows import get_web as _get_web
        from ...AxonWindows import unregister as _unregister_window

        shim = _get_web(name)
        if isinstance(shim, PywebviewWeb):
            _unregister_window(name, shim)
        fail_pending_for(
            name, f"web `{name}` 已经关闭", AxonNotConnectedError
        )
        self._dispatch("windowClosed", {"webName": name})
        self._safe_broadcast(name, "windowClosed", {"webName": name})

    def _on_loaded(self, name: str) -> None:
        """页面加载事件：预检失败就别把 ok 洗成 True（加载的是错误页）。"""
        state = self._last_load.get(name)
        if state is None:
            return
        if state.get("ok") is False:
            payload = json.dumps(
                {"name": "loadFailed", "data": {"webName": name, "url": state.get("url")}},
                ensure_ascii=False,
            )
            try:
                self._push(name, "event", payload)
            except Exception:  # noqa: BLE001 - 窗口可能正在销毁
                pass
            for cb in list(self._listeners.get("loadFailed", [])):
                try:
                    cb({"webName": name, "url": state.get("url")})
                except Exception:  # noqa: BLE001
                    pass
            return
        state["ok"] = True

    def last_load(self, name: str) -> dict[str, object]:
        """最近一次打开的结果：``ok`` 为 True/False/None（None = 预检通过但还没收到 loaded）。"""
        return dict(self._last_load.get(name, {"ok": None, "url": ""}))

    @staticmethod
    def _probe(url: str) -> bool:
        """打开前探一次：file 看存在，http(s) 看能不能连上；其余（data:/about:）直接放过。

        这不是导航结果，只能挡住「服务没起 / 路径写错」这类最常见的失败；
        真正的导航失败 pywebview 没有事件可收，``loaded`` 里只能看到错误页。
        """
        if url.startswith("file://"):
            from urllib.parse import unquote, urlparse

            path = unquote(urlparse(url).path)
            return os.path.exists(path)
        if url.startswith(("http://", "https://")):
            import urllib.error
            import urllib.request

            try:
                req = urllib.request.Request(url, method="GET")
                with urllib.request.urlopen(req, timeout=1.0):
                    return True
            except urllib.error.HTTPError:
                return True  # 401/403/404 说明服务活着，错误页由页面自己处理
            except Exception:  # noqa: BLE001
                return False
        return True

    def _safe_broadcast(
        self, exclude: str, name: str, data: dict[str, Any]
    ) -> None:
        """关窗回调里推事件：窗口正在销毁，任何异常都不能冒泡。"""
        try:
            payload = json.dumps({"name": name, "data": data}, ensure_ascii=False)
        except (TypeError, ValueError):
            return
        for web_name in list(self._windows):
            if web_name == exclude:
                continue
            try:
                self._push(web_name, "event", payload)
            except Exception:  # noqa: BLE001 - 目标窗口可能已关闭
                continue

    def close_window(self, name: str) -> None:
        """关窗（与 Qt 一致：走关闭守卫，有守卫时先发 windowCloseRequested）。"""
        window = self._windows.get(name)
        if window is None:
            return
        self.window_control(name, "close")

    def windows(self) -> list[str]:
        return list(self._windows)

    def eval(self, name: str, js: str) -> None:
        self._window(name).evaluate_js(js)

    def on(self, event: str, callback: EventCallback) -> None:
        self._listeners.setdefault(event, []).append(callback)

    def off(self, event: str, callback: EventCallback) -> None:
        handlers = self._listeners.get(event, [])
        if callback in handlers:
            handlers.remove(callback)

    def window_control(self, name: str, op: str, **kwargs: Any) -> Any:
        from ...AxonError import AxonCapabilityError

        window = self._window(name)
        track = self._track(name)
        if op == "flash":
            raise AxonCapabilityError("pywebview 不支持 window_control(op=flash)")
        if op == "skip_taskbar":
            raise AxonCapabilityError("pywebview 不支持 window_control(op=skip_taskbar)")
        if op == "set_max_size":
            raise AxonCapabilityError("pywebview 不支持 window_control(op=set_max_size)")
        if op in ("begin_system_move", "system_menu"):
            return False  # 没有原生拖窗/系统菜单：壳自己兜底（moveTo）
        if not track.shown:
            # start() 之前：pywebview 的窗口方法要等 shown（_shown_call 等 20s），先排队
            if op == "toggle_maximize":
                track.maximized = not track.maximized
                track.queued.append(("maximize" if track.maximized else "restore", {}))
                return track.maximized
            if op == "toggle_fullscreen":
                track.fullscreen = not track.fullscreen
                track.queued.append(("fullscreen", {"on": track.fullscreen}))
                return None
            if op == "fullscreen":
                track.fullscreen = bool(kwargs.get("on", True))
                track.queued.append((op, dict(kwargs)))
                return None
            if op == "close":
                if track.guard and not track.allowed:
                    self._dispatch_async("windowCloseRequested", {"webName": name})
                    return None
                track.queued.append(("close", {}))
                return None
            track.queued.append((op, dict(kwargs)))
            return None
        if op == "minimize":
            window.minimize()
            track.minimized = True
        elif op == "maximize":
            window.maximize()
            track.maximized = True
            track.minimized = False
        elif op == "restore":
            self._restore_window(window, track)
        elif op == "toggle_maximize":
            if track.maximized:
                self._restore_window(window, track)
                self._schedule_state(name)
                return False
            window.maximize()
            track.maximized = True
            track.minimized = False
            self._schedule_state(name)
            return True
        elif op == "fullscreen":
            on = bool(kwargs.get("on", True))
            if on != track.fullscreen:
                window.toggle_fullscreen()
                track.fullscreen = on
        elif op == "toggle_fullscreen":
            window.toggle_fullscreen()
            track.fullscreen = not track.fullscreen
        elif op == "close":
            if track.guard and not track.allowed:
                self._dispatch_async("windowCloseRequested", {"webName": name})
                return None
            self._close_window(name, window, track)
            return None
        elif op == "close_guard":
            track.guard = bool(kwargs.get("on", True))
            if not track.guard:
                track.allowed = False
            return None
        elif op == "confirm_close":
            track.allowed = True
            self._close_window(name, window, track)
            return None
        elif op == "always_on_top":
            window.on_top = bool(kwargs.get("on", True))
        elif op == "set_title":
            window.title = str(kwargs.get("title", ""))
        elif op == "show":
            window.show()
            track.visible = True
        elif op == "hide":
            window.hide()
            track.visible = False
        elif op == "move_to":
            window.move(int(kwargs.get("x", 0)), int(kwargs.get("y", 0)))
        elif op == "resize_to":
            window.resize(
                int(kwargs.get("width", 800)), int(kwargs.get("height", 600))
            )
        elif op == "move_by":
            window.move(
                int(window.x) + int(kwargs.get("dx", 0)),
                int(window.y) + int(kwargs.get("dy", 0)),
            )
        elif op == "set_bounds":
            window.resize(
                int(kwargs.get("width", 800)), int(kwargs.get("height", 600))
            )
            window.move(int(kwargs.get("x", 0)), int(kwargs.get("y", 0)))
        elif op == "center":
            self._center_window(window)
        elif op == "activate":
            self._activate_window(window)
        elif op == "set_min_size":
            self._set_min_size(
                window, int(kwargs.get("width", 0)), int(kwargs.get("height", 0))
            )
        elif op == "set_resizable":
            self._set_resizable(window, bool(kwargs.get("on", True)))
        elif op == "set_opacity":
            self._set_opacity(window, float(kwargs.get("value", 1.0)))
        else:
            raise AxonCapabilityError(f"pywebview 不支持 window_control(op={op})")
        self._schedule_state(name)
        return None

    @staticmethod
    def _restore_window(window: Any, track: _WindowTrack) -> None:
        """restore 要把「最大化 + 最小化」都解开（pywebview 的 restore 只管最小化）。"""
        if track.maximized:
            native = getattr(window, "native", None)
            unmaximize = getattr(native, "unmaximize", None)
            if callable(unmaximize):
                try:
                    unmaximize()
                except Exception:  # noqa: BLE001 - 交给 restore 兜底（Windows/macOS）
                    pass
        window.restore()
        track.maximized = False
        track.minimized = False

    def _center_window(self, window: Any) -> None:
        screens = self.screens()
        screen = next((s for s in screens if s.get("primary")), screens[0] if screens else None)
        if screen is None:
            return
        width = int(getattr(window, "width", 0) or 0)
        height = int(getattr(window, "height", 0) or 0)
        x = int(screen.get("x", 0)) + (int(screen.get("width", 0)) - width) // 2
        y = int(screen.get("y", 0)) + (int(screen.get("height", 0)) - height) // 2
        window.move(x, y)

    @staticmethod
    def _activate_window(window: Any) -> None:
        native = getattr(window, "native", None)
        present = getattr(native, "present", None)  # GTK
        if callable(present):
            present()
            return
        activate = getattr(native, "Activate", None)  # WinForms
        if callable(activate):
            activate()
            return
        make_key = getattr(native, "makeKeyAndOrderFront_", None)  # Cocoa
        if callable(make_key):
            make_key(None)
            return
        window.show()

    @staticmethod
    def _set_min_size(window: Any, width: int, height: int) -> None:
        from ...AxonError import AxonCapabilityError

        native = getattr(window, "native", None)
        set_request = getattr(native, "set_size_request", None)  # GTK
        if callable(set_request):
            set_request(width, height)
            return
        try:  # WinForms
            from System.Drawing import Size  # pyright: ignore[reportMissingImports]

            if native is not None:
                native.MinimumSize = Size(width, height)
                return
        except Exception:  # noqa: BLE001
            pass
        set_content = getattr(native, "setContentMinSize_", None)  # Cocoa
        if callable(set_content):
            set_content((width, height))
            return
        raise AxonCapabilityError(
            f"pywebview 宿主在当前平台不支持 window_control(op=set_min_size)"
        )

    @staticmethod
    def _set_resizable(window: Any, on: bool) -> None:
        from ...AxonError import AxonCapabilityError

        native = getattr(window, "native", None)
        set_resizable = getattr(native, "set_resizable", None)  # GTK
        if callable(set_resizable):
            set_resizable(on)
            window.resizable = on
            return
        try:  # WinForms
            from System.Windows.Forms import FormBorderStyle  # pyright: ignore[reportMissingImports]

            if native is not None:
                native.FormBorderStyle = (
                    FormBorderStyle.Sizable if on else FormBorderStyle.FixedSingle
                )
                window.resizable = on
                return
        except Exception:  # noqa: BLE001
            pass
        raise AxonCapabilityError(
            "pywebview 宿主在当前平台不支持 window_control(op=set_resizable)"
        )

    @staticmethod
    def _set_opacity(window: Any, value: float) -> None:
        from ...AxonError import AxonCapabilityError

        native = getattr(window, "native", None)
        set_opacity = getattr(native, "set_opacity", None)  # GTK
        if callable(set_opacity):
            set_opacity(value)
            return
        try:  # WinForms
            if native is not None:
                native.Opacity = value
                return
        except Exception:  # noqa: BLE001
            pass
        set_alpha = getattr(native, "setAlphaValue_", None)  # Cocoa
        if callable(set_alpha):
            set_alpha(value)
            return
        raise AxonCapabilityError(
            "pywebview 宿主在当前平台不支持 window_control(op=set_opacity)"
        )

    def window_state(self, name: str) -> dict[str, Any]:
        window = self._window(name)
        track = self._track(name)
        flags = _native_window_flags(window)
        if flags is not None:
            track.minimized = flags["minimized"]
            track.maximized = flags["maximized"]
            track.fullscreen = flags["fullscreen"]
        geom = dict(track.geom)
        if track.shown:
            try:
                geom = {
                    "x": int(window.x),
                    "y": int(window.y),
                    "width": int(window.width),
                    "height": int(window.height),
                }
                track.geom = geom
            except Exception:  # noqa: BLE001 - 正在关闭时读不到，用上次值
                pass
        # 字段名与 Qt / Tauri 宿主一致（alwaysOnTop / resizable），见
        # docs/design/ui-thread-and-shell.md 的 window_state 形状。
        # focused 没有可读入口（pywebview Window 没有焦点属性/事件）→ None；
        # visible/minimized/maximized/fullscreen 由事件 + 控制操作跟踪。
        return {
            "visible": track.visible,
            "focused": None,
            "minimized": track.minimized,
            "maximized": track.maximized,
            "fullscreen": track.fullscreen,
            "alwaysOnTop": bool(getattr(window, "on_top", False)),
            "resizable": bool(getattr(window, "resizable", True)),
            "x": geom["x"],
            "y": geom["y"],
            "width": geom["width"],
            "height": geom["height"],
        }

    def screens(self) -> list[dict[str, Any]]:
        try:
            import webview  # pyright: ignore[reportMissingImports]
        except Exception:  # noqa: BLE001 - 没装 pywebview 时按「没有屏幕信息」处理
            return []
        screens = getattr(webview, "screens", None)
        if not callable(screens):
            return []
        from typing import cast

        try:
            items = cast(list[Any], screens() or [])
            return [
                {
                    "x": int(getattr(s, "x", 0)),
                    "y": int(getattr(s, "y", 0)),
                    "width": int(getattr(s, "width", 0)),
                    "height": int(getattr(s, "height", 0)),
                    "scale": float(getattr(s, "scale", 1.0)),
                }
                for s in items
            ]
        except Exception:  # noqa: BLE001
            return []

    def run_on_ui(self, func: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        """把调用投递到 UI 线程（webview.start() 所在线程）。

        pywebview 没有公开的事件循环投递入口：GTK 用 ``GLib.idle_add``，
        WinForms 用 ``native.BeginInvoke``；别的情况（未 start / 无入口）抛
        ``AxonNotConnectedError``，不假装在 UI 线程上执行了。
        """
        from concurrent.futures import Future

        from ...AxonError import AxonNotConnectedError

        future: Future[Any] = Future()

        def run() -> None:
            try:
                future.set_result(func(*args, **kwargs))
            except Exception as exc:  # noqa: BLE001 - 语义：异常进 Future
                future.set_exception(exc)

        if self._ui_thread is None or threading.current_thread() is self._ui_thread:
            run()
            return future
        try:
            from gi.repository import GLib  # pyright: ignore[reportMissingImports]

            def tick() -> bool:
                run()
                return False

            GLib.idle_add(tick)
            return future
        except Exception:  # noqa: BLE001 - 没有 GTK
            pass
        window = next(iter(self._windows.values()), None)
        native = getattr(window, "native", None) if window is not None else None
        begin_invoke = getattr(native, "BeginInvoke", None)
        if callable(begin_invoke):
            try:
                import System  # pyright: ignore[reportMissingImports]

                begin_invoke(System.Action(run))
                return future
            except Exception:  # noqa: BLE001
                pass
        raise AxonNotConnectedError(
            "pywebview 宿主在当前平台没有 UI 线程投递入口（只有 GTK / WinForms 实现）"
        )

    def start(self, **kwargs: Any) -> None:
        import webview  # pyright: ignore[reportMissingImports]

        self._ui_thread = threading.current_thread()
        self._started = True
        webview.start(**kwargs)

    def _push(self, web_name: str, kind: str, payload: str) -> None:
        window = self._windows.get(web_name)
        if window is None:
            return
        track = self._tracks.get(web_name)
        if track is not None and track.closing:
            # 窗口正在关：pywebview 的 evaluate_js 会无限等主循环回调
            # （GTK 窗口销毁后 _evaluate_js 永不执行），推一条就把进程挂死。
            return
        # 参数必须是「JS 字符串字面量」：json.dumps 两次
        try:
            window.evaluate_js(
                f"window.__axonSignal({json.dumps(kind)}, {json.dumps(payload)})"
            )
        except Exception:  # noqa: BLE001 - 窗口正在关闭时 evaluate_js 会抛
            return
