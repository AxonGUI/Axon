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
        from ...AxonPYCall import AxonPYCall  # 局部导入：避免循环依赖

        AxonPYCall.returnReceiver(None, {"call_id": call_id, "state": state, "data": data})  # type: ignore[arg-type]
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
        reply = self.handle_request(request)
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
            action = payload[0].get("action") if isinstance(payload, list) and payload else None
            if action == "windows":
                return list(self._windows_provider())
            if action == "call":
                target_web = str(payload[0].get("web_name") or self._web_name)
                peer = self.peers.get(target_web) or self
                return peer.dispatch_cross(payload[0])
            if action == "broadcast":
                exclude = str(payload[0].get("exclude") or "")
                results = []
                for web, peer in self.peers.items():
                    if web == exclude:
                        continue
                    try:
                        results.append(
                            {
                                "webName": web,
                                "ok": True,
                                "value": peer.dispatch_cross(payload[0]),
                            }
                        )
                    except Exception as exc:  # noqa: BLE001 - 单窗口失败不影响其他窗口
                        results.append(
                            {"webName": web, "ok": False, "error": str(exc)}
                        )
                return results
            if action == "emit":
                count = 0
                for peer in self.peers.values():
                    peer._dispatch(
                        {
                            "controller_id": "AxonEvent",
                            "prop": "dispatchEvent",
                            "type": "call",
                            "args": [payload[0].get("type"), *(payload[0].get("args") or [])],
                        }
                    )
                    count += 1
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
        AxonKernel.auto_register(_NamedWeb())  # type: ignore[arg-type]
        self._controllers.update(AxonKernel.controllerDict.get(name, {}))
        bridge = AxonBridge(
            self._controllers,
            self._push,
            name,
            lambda: list(self._windows),
            caps=self.caps(),
        )
        opts = options if isinstance(options, dict) else {}
        window = webview.create_window(
            title=name,
            url=url,
            js_api=bridge,
            frameless=bool(opts.get("frameless", False)),
            easy_drag=bool(opts.get("frameless", False)),
        )
        bridge.attach_window(window)
        self._windows[name] = window
        reachable = self._probe(url)
        self._last_load[name] = {"ok": None if reachable else False, "url": url}
        loaded = getattr(getattr(window, "events", None), "loaded", None)
        if loaded is not None:
            loaded += lambda: self._on_loaded(name)
        self._bridges[name] = bridge
        from ...AxonGUI import AxonGUI  # 局部导入：避免循环依赖

        shim = PywebviewWeb(bridge)
        bridge.web = shim
        AxonGUI.instance_dict[name] = shim  # type: ignore[assignment]
        for peer in self._bridges.values():
            peer.peers = {k: b for k, b in self._bridges.items() if k != peer._web_name}
        closed = getattr(getattr(window, "events", None), "closed", None)
        if closed is not None:
            closed += lambda: self._safe_broadcast(
                name, "windowClosed", {"web_name": name}
            )
        return window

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
        window = self._windows.pop(name, None)
        if window is not None:
            window.destroy()

    def windows(self) -> list[str]:
        return list(self._windows)

    def eval(self, name: str, js: str) -> None:
        window = self._windows.get(name)
        if window is not None:
            window.evaluate_js(js)

    def on(self, event: str, callback: EventCallback) -> None:
        self._listeners.setdefault(event, []).append(callback)

    def off(self, event: str, callback: EventCallback) -> None:
        handlers = self._listeners.get(event, [])
        if callback in handlers:
            handlers.remove(callback)

    def window_control(self, name: str, op: str, **kwargs: Any) -> None:
        window = self._windows.get(name)
        if window is None:
            return
        if op == "minimize":
            window.minimize()
        elif op == "maximize":
            window.maximize()
        elif op == "restore":
            window.restore()
        elif op == "fullscreen":
            window.toggle_fullscreen()
        elif op == "close":
            window.destroy()
        else:
            from ...AxonError import AxonCapabilityError

            raise AxonCapabilityError(
                f"pywebview 不支持 window_control(op={op})；caps 里只有 5 种操作"
            )

    def window_state(self, name: str) -> dict[str, Any]:
        window = self._windows.get(name)
        if window is None:
            from ...AxonError import AxonNotConnectedError

            raise AxonNotConnectedError(f"窗口不存在: {name}")
        # pywebview 的 Window 只保证 x / y / width / height / resizable / on_top 可读
        # （window.py:91-138）。最小化/最大化/全屏只有构造参数与**事件**
        # （events.minimized 等），没有可读回的状态；visible/focused 连属性都没有。
        # 这些字段返回 None = 「该后端不报告」，不拿 False 冒充「没最小化」。
        # 字段名与 Qt/Tauri 宿主一致（alwaysOnTop / resizable），见
        # docs/design/ui-thread-and-shell.md 的 window_state 形状。
        return {
            "visible": None,
            "focused": None,
            "minimized": None,
            "maximized": None,
            "fullscreen": None,
            "alwaysOnTop": bool(getattr(window, "on_top", False)),
            "resizable": bool(getattr(window, "resizable", True)),
            "x": int(getattr(window, "x", 0) or 0),
            "y": int(getattr(window, "y", 0) or 0),
            "width": int(getattr(window, "width", 0) or 0),
            "height": int(getattr(window, "height", 0) or 0),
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
        # pywebview 的 API 调用本身在主线程；MVP 直接执行
        return func(*args, **kwargs)

    def start(self, **kwargs: Any) -> None:
        import webview  # pyright: ignore[reportMissingImports]

        self._started = True
        webview.start(**kwargs)

    def _push(self, web_name: str, kind: str, payload: str) -> None:
        window = self._windows.get(web_name)
        if window is None:
            return
        # 参数必须是「JS 字符串字面量」：json.dumps 两次
        try:
            window.evaluate_js(
                f"window.__axonSignal({json.dumps(kind)}, {json.dumps(payload)})"
            )
        except Exception:  # noqa: BLE001 - 窗口正在关闭时 evaluate_js 会抛
            return
