"""pywebview 宿主的分派逻辑（不需要 GTK / pywebview 本体）。

用法：`uv run python tests/run_pywebview_host_tests.py`
"""

from __future__ import annotations

import json
import re
import sys
import traceback

from axon.hosts.pywebview import AxonBridge, PyWebviewHost


class Echo:
    def __init__(self) -> None:
        self.total = 1
        self.name = "echo"

    def add(self, a: int, b: int) -> int:
        return a + b

    def boom(self) -> None:
        raise ValueError("boom")


def env_reports_caps() -> None:
    bridge, _ = make()
    bridge._caps = frozenset({"window.frameless"})
    env = bridge.axon_env()
    assert env["caps"] == ["window.frameless"], env
    assert env["host"] == "pywebview", env


def caps_and_frameless() -> None:
    import sys
    import types

    host = PyWebviewHost()
    assert "window.frameless" in host.caps(), host.caps()
    assert "window.tray" not in host.caps()
    assert "tray" not in host.caps()
    assert "window.drag" not in host.caps()

    seen: dict[str, object] = {}
    fake = types.ModuleType("webview")

    def create_window(**kwargs: object) -> object:
        seen.update(kwargs)
        return types.SimpleNamespace(events=None)

    fake.create_window = create_window  # pyright: ignore[reportAttributeAccessIssue]
    fake.screens = lambda: [types.SimpleNamespace(x=0, y=0, width=1920, height=1080, scale=1.0)]
    sys.modules["webview"] = fake
    try:
        host.open_window("w", "about:blank", {"frameless": True})
        state = host.window_state("w")
        screens = host.screens()
    finally:
        sys.modules.pop("webview", None)
    assert seen.get("frameless") is True, seen
    assert seen.get("easy_drag") is True, seen
    # window_state 字段名与 Qt / Tauri 宿主一致（docs/design/ui-thread-and-shell.md）
    assert set(state) == {
        "visible",
        "minimized",
        "maximized",
        "fullscreen",
        "focused",
        "alwaysOnTop",
        "resizable",
        "x",
        "y",
        "width",
        "height",
    }, state
    assert state["alwaysOnTop"] is False and state["resizable"] is True, state
    # 不可观测的状态字段必须是 None（不拿 False/True 冒充事实）
    for key in ("visible", "focused", "minimized", "maximized", "fullscreen"):
        assert state[key] is None, (key, state)
    assert screens and screens[0]["width"] == 1920, screens
    # 未知窗口抛具名错误，与 Qt / Tauri 宿主一致（不是返回 {"exists": False}）
    from axon.AxonError import AxonNotConnectedError

    try:
        host.window_state("nope")
    except AxonNotConnectedError:
        pass
    else:
        raise AssertionError("未知窗口的 window_state 应抛 AxonNotConnectedError")


def probe_and_last_load(tmp: str = "") -> None:
    from axon.hosts.pywebview import PyWebviewHost

    host = PyWebviewHost()
    assert host._probe("data:text/html,hi") is True
    assert host._probe("file:///definitely/not/here.html") is False
    assert host._probe("http://127.0.0.1:1/nope") is False
    assert host.last_load("main")["ok"] is None


def unsupported_window_control_raises() -> None:
    from axon.hosts.pywebview import PyWebviewHost
    from axon.AxonError import AxonCapabilityError

    class _Win:
        pass

    host = PyWebviewHost()
    host._windows["main"] = _Win()
    try:
        host.window_control("main", "activate")
    except AxonCapabilityError as exc:
        assert "window_control(op=activate)" in str(exc), exc
    else:  # pragma: no cover
        raise AssertionError("unsupported op 应该抛 AxonCapabilityError")


def unsupported_shell_primitives_raise() -> None:
    """没声明的壳原语必须抛 AxonCapabilityError，不能静默 no-op。"""
    from axon.hosts.pywebview import PyWebviewHost
    from axon.AxonError import AxonCapabilityError

    host = PyWebviewHost()
    for name, func in (
        ("set_drag_regions", lambda: host.set_drag_regions("main", [])),
        ("popup_menu", lambda: host.popup_menu("main", {}, "r1")),
        ("close_menu", lambda: host.close_menu("main")),
    ):
        try:
            func()
        except AxonCapabilityError:
            continue
        raise AssertionError(f"{name} 没有抛 AxonCapabilityError")


def per_window_controller_not_host_global() -> None:
    """按窗口注册的控制器不进 host 级表（否则两个窗口会抢同一个 Window）。"""
    from axon.hosts.pywebview import PyWebviewHost
    from axon import AxonKernel

    class _A:
        pass

    host = PyWebviewHost()
    a = _A()
    host.register_controller(a, "w1", "Window")
    assert "Window" not in host._controllers, host._controllers
    assert AxonKernel.get("w1", "Window") is a
    AxonKernel.unregister("Window", "w1")


def make() -> tuple[AxonBridge, list[tuple[str, str, str]]]:
    pushes: list[tuple[str, str, str]] = []
    bridge = AxonBridge(
        {"Echo": Echo()}, lambda w, k, p: pushes.append((w, k, p)), "main"
    )
    return bridge, pushes


def call_roundtrip() -> None:
    bridge, _ = make()
    reply = json.loads(
        bridge.handle_request(
            {
                "call_id": "c1",
                "web_name": "main",
                "controller_id": "Echo",
                "prop": "add",
                "type": "call",
                "args": [2, 3],
                "kwargs": {},
            }
        )
    )
    assert reply == ["c1", "resolve", 5], reply


def get_and_set() -> None:
    bridge, _ = make()
    got = json.loads(
        bridge.handle_request(
            {"call_id": "g", "controller_id": "Echo", "prop": "total", "type": "get"}
        )
    )
    assert got == ["g", "resolve", 1], got
    json.loads(
        bridge.handle_request(
            {
                "call_id": "s",
                "controller_id": "Echo",
                "prop": "total",
                "type": "set",
                "args": [9],
            }
        )
    )
    got = json.loads(
        bridge.handle_request(
            {"call_id": "g2", "controller_id": "Echo", "prop": "total", "type": "get"}
        )
    )
    assert got == ["g2", "resolve", 9], got


def reject_unknown_controller() -> None:
    bridge, _ = make()
    reply = json.loads(
        bridge.handle_request(
            {"call_id": "x", "controller_id": "Nope", "prop": "add", "type": "call"}
        )
    )
    assert reply[0] == "x" and reply[1] == "reject", reply
    assert "Controller Nope not found" in reply[2], reply


def error_travels_as_reject() -> None:
    bridge, _ = make()
    reply = json.loads(
        bridge.handle_request(
            {"call_id": "e", "controller_id": "Echo", "prop": "boom", "type": "call"}
        )
    )
    assert reply[1] == "reject", reply
    assert reply[2].startswith("ValueError: boom"), reply


def axon_handle_pushes_reply() -> None:
    bridge, pushes = make()
    assert (
        bridge.axon_handle(
            json.dumps(
                {
                    "call_id": "p",
                    "controller_id": "Echo",
                    "prop": "add",
                    "type": "call",
                    "args": [1, 2],
                }
            )
        )
        == "{}"
    )
    assert len(pushes) == 1, pushes
    web_name, kind, payload = pushes[0]
    assert (web_name, kind) == ("main", "reply"), pushes
    assert json.loads(payload) == ["p", "resolve", 3], payload


class FakeWindow:
    """假窗口：把 `__axonInbound(json)` 当成 JS 侧执行，立刻回 `axon_return`。"""

    def __init__(self, bridge: AxonBridge) -> None:
        self._bridge = bridge

    def evaluate_js(self, script: str) -> None:
        match = re.search(r"__axonInbound\((.*)\)$", script)
        assert match, script
        payload = json.loads(json.loads(match.group(1)))
        assert payload["controller_id"] == "JsEcho"
        assert payload["prop"] == "add"
        # 与 PyWebviewTransport 的真实形状一致：对象 {call_id, state, data}。
        self._bridge.axon_return(
            json.dumps(
                {
                    "call_id": payload["call_id"],
                    "state": "resolve",
                    "data": sum(payload["args"]),
                }
            )
        )


def py2js_roundtrip() -> None:
    bridge, _ = make()
    bridge.attach_window(FakeWindow(bridge))
    assert bridge.call_js("JsEcho", "add", [40, 2]) == 42


def multi_window_registry() -> None:
    """第二个窗口也登记到宿主：`open_window` 不该只认构造时那一个。"""
    import sys
    import types

    from axon.hosts.pywebview import PyWebviewHost

    fake = types.ModuleType("webview")
    fake.create_window = lambda **kw: types.SimpleNamespace(
        destroy=lambda: None, title=kw.get("title")
    )  # type: ignore[attr-defined]
    saved = sys.modules.get("webview")
    sys.modules["webview"] = fake
    try:
        host = PyWebviewHost()
        host.open_window("main", "http://127.0.0.1/")
        host.open_window("second", "http://127.0.0.1/2")
        assert host.windows() == ["main", "second"], host.windows()
        host.close_window("second")
        assert host.windows() == ["main"], host.windows()
    finally:
        if saved is None:
            del sys.modules["webview"]
        else:
            sys.modules["webview"] = saved


def cross_window_call_and_broadcast() -> None:
    """AxonCross 的 call/broadcast/emit 落到宿主里另一个 bridge。"""
    import sys
    import types

    from axon.hosts.pywebview import PyWebviewHost

    fake = types.ModuleType("webview")
    fake.create_window = lambda **kw: types.SimpleNamespace(
        destroy=lambda: None, title=kw.get("title")
    )  # type: ignore[attr-defined]
    saved = sys.modules.get("webview")
    sys.modules["webview"] = fake
    try:
        host = PyWebviewHost()
        host.register_controller(Echo())
        host.open_window("main", "http://127.0.0.1/")
        host.open_window("second", "http://127.0.0.1/2")
        main_bridge = host._bridges["main"]

        reply = json.loads(
            main_bridge.handle_request(
                {
                    "call_id": "x",
                    "controller_id": "AxonCrossCallHandler",
                    "prop": "onCall",
                    "type": "call",
                    "args": [
                        {
                            "action": "call",
                            "web_name": "second",
                            "controller_id": "Echo",
                            "func": "add",
                            "args": [2, 3],
                        }
                    ],
                }
            )
        )
        assert reply == ["x", "resolve", 5], reply

        results = json.loads(
            main_bridge.handle_request(
                {
                    "call_id": "b",
                    "controller_id": "AxonCrossCallHandler",
                    "prop": "onCall",
                    "type": "call",
                    "args": [
                        {
                            "action": "broadcast",
                            "controller_id": "Echo",
                            "func": "add",
                            "args": [1, 1],
                            "exclude": "main",
                        }
                    ],
                }
            )
        )
        assert results[1] == "resolve", results
        assert results[2] == [{"webName": "second", "ok": True, "value": 2}], results
    finally:
        if saved is None:
            del sys.modules["webview"]
        else:
            sys.modules["webview"] = saved


def kernel_call_routes_to_window() -> None:
    """内核 `AxonCall.call(web_name, …)` 经 `PywebviewWeb` 通道到该窗口的 `__axonInbound`。"""
    import sys
    import types

    from axon.AxonGUI import AxonGUI
    from axon.AxonPYCall import call as axon_call
    from axon.hosts.pywebview import PyWebviewHost

    fake = types.ModuleType("webview")
    fake.create_window = lambda **kw: types.SimpleNamespace(
        destroy=lambda: None, title=kw.get("title")
    )  # type: ignore[attr-defined]
    saved = sys.modules.get("webview")
    sys.modules["webview"] = fake
    try:
        host = PyWebviewHost()
        host.open_window("main", "http://127.0.0.1/")
        window = host._windows["main"]
        sent: list[str] = []

        def evaluate_js(script: str) -> None:
            sent.append(script)
            match = re.search(r"__axonInbound\((.*)\)$", script)
            assert match, script
            payload = json.loads(json.loads(match.group(1)))
            host._bridges["main"].axon_return(
                json.dumps(
                    {
                        "call_id": payload["call_id"],
                        "state": "resolve",
                        "data": sum(payload["args"]),
                    }
                )
            )

        window.evaluate_js = evaluate_js  # type: ignore[attr-defined]
        result = axon_call("main", "JsEcho", "add", [40, 2]).result(timeout=5)
        assert result == 42, result
        assert sent, "没有发出 __axonInbound"
        assert AxonGUI.get_web("main") is not None
    finally:
        AxonGUI.instance_dict.pop("main", None)
        if saved is None:
            del sys.modules["webview"]
        else:
            sys.modules["webview"] = saved


CHECKS = [
    ("call_roundtrip", call_roundtrip),
    ("get_and_set", get_and_set),
    ("reject_unknown_controller", reject_unknown_controller),
    ("error_travels_as_reject", error_travels_as_reject),
    ("axon_handle_pushes_reply", axon_handle_pushes_reply),
    ("py2js_roundtrip", py2js_roundtrip),
    ("multi_window_registry", multi_window_registry),
    ("cross_window_call_and_broadcast", cross_window_call_and_broadcast),
    ("env_reports_caps", env_reports_caps),
    ("caps_and_frameless", caps_and_frameless),
    ("probe_and_last_load", probe_and_last_load),
    ("unsupported_window_control_raises", unsupported_window_control_raises),
    ("unsupported_shell_primitives_raise", unsupported_shell_primitives_raise),
    ("per_window_controller_not_host_global", per_window_controller_not_host_global),
    ("kernel_call_routes_to_window", kernel_call_routes_to_window),
]


def main() -> int:
    failed = 0
    for name, fn in CHECKS:
        try:
            fn()
            print(f"[PASS] {name}")
        except Exception:  # noqa: BLE001
            failed += 1
            print(f"[FAIL] {name}")
            traceback.print_exc()
    print(f"共 {len(CHECKS)} 条, 失败 {failed} 条")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
