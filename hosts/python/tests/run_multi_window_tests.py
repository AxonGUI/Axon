"""跨窗口交互验证：开两个真窗口，用它们互相调。

    hosts/python/.venv/bin/python hosts/python/tests/run_multi_window_tests.py

和 `run_web_tests.py` 一样需要真 Qt WebEngine（offscreen 即可），
会开两个 `AxonGUI`：web_name = "A" 与 "B"，都加载 `web/multi.html`。
"""

from __future__ import annotations

import functools
import http.server
import json
import os
import socketserver
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")
os.environ.setdefault(
    "QTWEBENGINE_CHROMIUM_FLAGS",
    "--no-sandbox --disable-gpu --disable-dev-shm-usage --disable-software-rasterizer",
)

sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[0]))

from PySide6.QtWidgets import QApplication  # noqa: E402

from axon import AxonCross, AxonEvent  # noqa: E402
from axon.hosts.pyside6 import AxonGUI, AxonMagicGUI  # noqa: E402

WEB_DIR = HERE / "web"
BUNDLE = WEB_DIR / "axon.bundle.js"
REPORT = HERE / "last_multi_window_report.json"


def build_bundle() -> None:
    esbuild = REPO / "core-js" / "node_modules" / ".bin" / "esbuild"
    if not esbuild.exists():
        raise SystemExit("缺少 esbuild: 先执行 `cd core-js && npm ci`")
    print("[multi] 打包 core-js → axon.bundle.js")
    subprocess.run(
        [
            str(esbuild),
            str(REPO / "core-js" / "lib" / "index.ts"),
            "--bundle",
            "--format=iife",
            "--global-name=AxonLib",
            "--target=es2022",
            "--log-level=warning",
            f"--outfile={BUNDLE}",
        ],
        check=True,
    )


def start_server(directory: Path):
    socketserver.TCPServer.allow_reuse_address = True
    handler = functools.partial(
        http.server.SimpleHTTPRequestHandler, directory=str(directory)
    )
    handler.log_message = lambda *a, **k: None  # type: ignore[method-assign]
    httpd = socketserver.TCPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


class Driver:
    """跑 JS 并等结果：runJavaScript 的回调要靠主线程转事件循环才会来。"""

    def __init__(self, app: QApplication):
        self.app = app

    def eval(self, view: AxonGUI, code: str, timeout: float = 15.0):
        box: list = []
        view.page().runJavaScript(code, 0, box.append)
        deadline = time.time() + timeout
        while not box and time.time() < deadline:
            self.app.processEvents()
            time.sleep(0.005)
        if not box:
            raise TimeoutError(f"JS 没在 {timeout}s 内返回: {code[:80]}")
        return box[0]

    def wait(self, view: AxonGUI, expr: str, timeout: float = 20.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                if self.eval(view, expr, timeout=2.0):
                    return True
            except TimeoutError:
                pass
            self.app.processEvents()
            time.sleep(0.02)
        raise TimeoutError(f"等不到条件: {expr}")

    def assert_js(
        self,
        view: AxonGUI,
        key: str,
        thunk: str,
        check,
        timeout: float = 20.0,
    ):
        """在页面里跑 thunk（一个返回 Promise 的箭头函数），把结果交给 check 判。"""
        self.eval(view, f"window.__assert({json.dumps(key)}, {thunk})")
        deadline = time.time() + timeout
        payload = None
        while time.time() < deadline:
            raw = self.eval(view, f"JSON.stringify(window.__out[{json.dumps(key)}] ?? null)")
            if raw and raw != "null":
                payload = json.loads(raw)
                break
            self.app.processEvents()
            time.sleep(0.02)
        if payload is None:
            return False, f"超时（等 {key}）"
        if not payload.get("ok"):
            return False, f"JS 抛错: {payload.get('error')}"
        value = payload.get("value")
        try:
            ok = check(value)
        except Exception as exc:  # noqa: BLE001
            return False, f"判据异常 {exc}: value={value!r}"
        return bool(ok), f"value={value!r}"


def wait_future(app: QApplication, future, timeout: float = 15.0):
    """等一个 Future：主线程必须继续转 Qt 事件循环，否则 JS 的回包永远进不来。"""
    deadline = time.time() + timeout
    while not future.done() and time.time() < deadline:
        app.processEvents()
        time.sleep(0.005)
    if not future.done():
        raise TimeoutError(f"Future 在 {timeout}s 内没有结果")
    return future.result()


def main() -> int:
    if "--no-build" not in sys.argv:
        build_bundle()
    elif not BUNDLE.exists():
        raise SystemExit("没有 axon.bundle.js，去掉 --no-build 先打包")

    httpd = start_server(WEB_DIR)
    base = f"http://127.0.0.1:{httpd.server_address[1]}/multi.html"

    app = QApplication(sys.argv[:1])
    AxonMagicGUI()
    driver = Driver(app)

    win_a = AxonGUI("A", f"{base}?web=A")
    win_b = AxonGUI("B", f"{base}?web=B")
    win_a.resize(900, 620)
    win_b.resize(900, 620)
    win_a.show()
    win_b.show()

    results: list[dict] = []

    def record(name: str, ok: bool, detail: str = ""):
        results.append({"name": name, "ok": bool(ok), "detail": detail})
        print(f"  {'PASS' if ok else 'FAIL'}  {name}{'' if ok else '  ← ' + detail}")

    try:
        for name, win in (("A", win_a), ("B", win_b)):
            driver.wait(win, "!!window.__ready")
            state = driver.eval(win, "JSON.stringify(window.__multi)")
            info = json.loads(state)
            record(f"boot/{name}", bool(info.get("connected")), state)

        # 1. 有哪些窗口
        ok, detail = driver.assert_js(
            win_a,
            "windows_list",
            "async () => await AxonCross.windows()",
            lambda v: sorted(v) == ["A", "B"],
        )
        record("windows/from-js", ok, detail)

        # 2. A 调 B（摊开传参）
        ok, detail = driver.assert_js(
            win_a,
            "a_to_b",
            'async () => await AxonCross.web("B").Node.echo("hi", 1)',
            lambda v: v == '["hi",1]',
        )
        record("call/a-to-b", ok, detail)

        # 3. A 调 B（带 kwargs + 超时）
        ok, detail = driver.assert_js(
            win_a,
            "a_to_b_kwargs",
            "async () => await AxonCross.call({ web: 'B', controller: 'Node', func: 'echo', args: ['x'], kwargs: { k: 1 }, timeout: 5000 })",
            lambda v: v == '["x",{"k":1}]',
        )
        record("call/a-to-b-kwargs", ok, detail)

        # 4. B 调 A（反方向）
        ok, detail = driver.assert_js(
            win_b,
            "b_to_a",
            'async () => await AxonCross.web("A").Node.echo("back")',
            lambda v: v == '["back"]',
        )
        record("call/b-to-a", ok, detail)

        # 5. 广播：每个窗口各自返回自己的名字
        ok, detail = driver.assert_js(
            win_a,
            "broadcast",
            'async () => await AxonCross.broadcast({ controller: "Node", func: "who" })',
            lambda v: len(v) == 2 and all(item["ok"] for item in v)
            and sorted(item["value"] for item in v) == ["A", "B"],
        )
        record("broadcast/from-js", ok, detail)

        # 6. 事件：发到所有窗口（等 emit 自己 settle，再分别看两个窗口收到没有）
        ok, detail = driver.assert_js(
            win_a,
            "emit",
            'async () => await AxonCross.emit("cross:ping", "hello")',
            lambda v: v.get("count") == 2,
        )
        record("emit/all/settles", ok, detail)
        for name, win in (("A", win_a), ("B", win_b)):
            deadline = time.time() + 5
            got = []
            while time.time() < deadline:
                got = json.loads(driver.eval(win, "JSON.stringify(window.__events)"))
                if "hello" in got:
                    break
                app.processEvents()
                time.sleep(0.1)
            record(f"emit/all/{name}", "hello" in got, f"events={got}")

        # 7. 事件：只发一个窗口
        wait_future(app, AxonCross.emit_to("B", "cross:from-py", "only-b"), 10)
        time.sleep(0.4)
        events_b = json.loads(driver.eval(win_b, "JSON.stringify(window.__events)"))
        events_a = json.loads(driver.eval(win_a, "JSON.stringify(window.__events)"))
        record("emit/to-one", "py:only-b" in events_b and "py:only-b" not in events_a,
               f"A={events_a} B={events_b}")

        # 8. 嵌套：A → B → A，不能互相卡死
        ok, detail = driver.assert_js(
            win_a,
            "nested",
            'async () => await AxonCross.web("B").Node.chain("A")',
            lambda v: v == "A",
        )
        record("nested/a-b-a", ok, detail)

        # 9. 错误隔离：B 里的异常要能传回 A
        ok, detail = driver.assert_js(
            win_a,
            "error",
            'async () => { try { await AxonCross.web("B").Node.boom(); return "没抛"; } catch (e) { return String(e.message || e); } }',
            lambda v: "node-boom" in v,
        )
        record("error/propagates", ok, detail)

        # 10. Python → 所有窗口
        futures = AxonCross.broadcast("Node", "who")
        values = sorted(wait_future(app, f, 10) for f in futures.values())
        record("py/broadcast", values == ["A", "B"], f"values={values}")

        # 11. 共享 Store 跨窗口
        driver.eval(win_a, "window.__AxonStore.shared.set('cross:key', 'from-a')")
        shared_value = None
        deadline = time.time() + 8
        while time.time() < deadline:
            raw = driver.eval(
                win_b, "JSON.stringify(window.__AxonStore.shared.get('cross:key'))"
            )
            if raw and raw != "null":
                shared_value = json.loads(raw)
                break
            app.processEvents()
            time.sleep(0.1)
        record(
            "store/shared-cross-window",
            shared_value == "from-a",
            f"B 读到 {shared_value!r}",
        )

        # 12. 加载失败要看得见：以前不看 loadFinished 的 ok, 失败也被当成
        # 「页面已加载、通道迟迟不就绪」, 症状模糊到没法查。这里开一个必然
        # 加载失败的窗口，核对 last_load / loadFailed / 未就绪三件事。
        failed_events: list = []
        AxonEvent.add_listener("loadFailed", failed_events.append)
        win_bad = AxonGUI("bad", "file:///nonexistent/axon-page.html")
        win_bad.show()
        try:
            deadline = time.time() + 20
            while win_bad.last_load is None and time.time() < deadline:
                app.processEvents()
                time.sleep(0.02)
            load = win_bad.last_load or {}
            record(
                "load/failure-recorded",
                load.get("ok") is False and "nonexistent" in str(load.get("url")),
                f"last_load={load}",
            )
            record(
                "load/failure-not-ready",
                win_bad._page_loaded is False and win_bad.render_crashed is False,
                f"page_loaded={win_bad._page_loaded} crashed={win_bad.render_crashed}",
            )
            record(
                "load/failure-event",
                any(e.get("webName") == "bad" for e in failed_events),
                f"events={failed_events}",
            )

            # 12b. 窗口还在但未就绪（页面没完成 AxonInit）：立即失败，不等 timeout
            t0 = time.time()
            try:
                wait_future(app, AxonCross.call("bad", "Node", "who", timeout=5), 3)
                record("not-ready/py-call", False, "本应报错却成功了")
            except Exception as exc:  # noqa: BLE001
                took = time.time() - t0
                record(
                    "not-ready/py-call",
                    type(exc).__name__ == "AxonWindowNotReadyError"
                    and "还没有就绪" in str(exc)
                    and took < 1.5,
                    f"{type(exc).__name__}: {exc} in {took:.2f}s",
                )
            t0 = time.time()
            try:
                wait_future(app, AxonCross.emit_to("bad", "cross:ping", "x"), 3)
                record("not-ready/py-emit-to", False, "本应报错却成功了")
            except Exception as exc:  # noqa: BLE001
                took = time.time() - t0
                record(
                    "not-ready/py-emit-to",
                    type(exc).__name__ == "AxonWindowNotReadyError" and took < 1.5,
                    f"{type(exc).__name__}: {exc} in {took:.2f}s",
                )
            ok, detail = driver.assert_js(
                win_a,
                "not_ready_js",
                'async () => { const t0 = Date.now(); try { await AxonCross.web("bad").Node.who(); return "no-error"; } catch (e) { return `${e.name}|${Date.now() - t0}|${e.message}`; } }',
                lambda v: v.startswith("AxonRemoteError|")
                and "AxonWindowNotReadyError: 窗口 `bad` 还没有就绪（页面还没有完成 AxonInit）" in v,
            )
            record("not-ready/js-call", ok, detail)
            ok, detail = driver.assert_js(
                win_a,
                "not_ready_broadcast",
                'async () => { const r = await AxonCross.broadcast({ controller: "Node", func: "who" }); const bad = r.find((x) => x.web === "bad"); return { len: r.length, bad, keys: Object.keys(r[0] || {}), good: r.filter((x) => x.ok).map((x) => x.value).sort() }; }',
                lambda v: v.get("len") == 3
                and v.get("bad", {}).get("ok") is False
                and str(v.get("bad", {}).get("error", "")).startswith("AxonWindowNotReadyError: 窗口 `bad` 还没有就绪")
                and v.get("good") == ["A", "B"],
            )
            record("not-ready/js-broadcast", ok, detail)
            ok, detail = driver.assert_js(
                win_a,
                "not_ready_emit",
                'async () => await AxonCross.emit("cross:ping", "not-ready-skip")',
                lambda v: v.get("count") == 2,
            )
            record("not-ready/js-emit-skip", ok, detail)
        finally:
            AxonEvent.remove_listener("loadFailed", failed_events.append)
            win_bad.close()
            win_bad.deleteLater()

        # 12. 超时：目标窗口慢，调用方按 timeout 放弃
        ok, detail = driver.assert_js(
            win_a,
            "timeout",
            "async () => { try { await AxonCross.call({ web: 'B', controller: 'Node', func: 'slow', args: [800], timeout: 120 }); return '没超时'; } catch (e) { return `${e.name}|${e.code}|${e.message}`; } }",
            lambda v: v.startswith("AxonTimeoutError|TIMEOUT|"),
        )
        record("call/timeout", ok, detail)

        # 13. 窗口关掉之后要从窗口表里消失
        win_b.close()
        app.processEvents()
        deadline = time.time() + 8
        while time.time() < deadline and "B" in AxonCross.windows():
            app.processEvents()
            time.sleep(0.05)
        record("lifecycle/closed-removed", AxonCross.windows() == ["A"], f"windows={AxonCross.windows()}")
        try:
            wait_future(app, AxonCross.call("B", "Node", "who"), 3)
            record("lifecycle/call-closed", False, "本应报错却成功了")
        except Exception as exc:  # noqa: BLE001
            record("lifecycle/call-closed", "not found" in str(exc), str(exc))

        # 宿主契约（Step 1a）：Pyside6Host 与 AxonGUI 是同一份窗口表
        from axon.hosts import Pyside6Host
        from axon.hosts.pyside6 import host as pyside6_host

        record(
            "host/caps-no-sync",
            isinstance(pyside6_host, Pyside6Host) and "sync" not in pyside6_host.caps(),
            f"caps={sorted(pyside6_host.caps())}",
        )
        record(
            "host/windows-shared",
            pyside6_host.windows() == AxonGUI.windows(),
            f"host={pyside6_host.windows()} gui={AxonGUI.windows()}",
        )
        probe = pyside6_host.open_window("HostProbe", f"{base}?web=HostProbe")
        probe.resize(400, 300)
        probe.show()
        record(
            "host/open-window",
            "HostProbe" in pyside6_host.windows(),
            f"windows={pyside6_host.windows()}",
        )
        pyside6_host.close_window("HostProbe")
        deadline = time.time() + 5
        while time.time() < deadline and "HostProbe" in AxonGUI.windows():
            app.processEvents()
            time.sleep(0.05)
        record(
            "host/close-window",
            "HostProbe" not in pyside6_host.windows(),
            f"windows={pyside6_host.windows()}",
        )
        probe_frameless = pyside6_host.open_window(
            "FramelessProbe", f"{base}?web=FramelessProbe", {"frameless": True}
        )
        from PySide6.QtCore import Qt as _Qt

        record(
            "host/frameless-window",
            bool(probe_frameless.windowFlags() & _Qt.WindowType.FramelessWindowHint),
            f"flags={int(probe_frameless.windowFlags().value)}",
        )
        pyside6_host.close_window("FramelessProbe")
        deadline = time.time() + 5
        while time.time() < deadline and "FramelessProbe" in AxonGUI.windows():
            app.processEvents()
            time.sleep(0.05)

        # UI 线程投递（Step S1）：工作线程调用，函数必须在 UI 线程执行
        import queue as _queue
        import threading as _threading

        from axon import ui_call

        got: _queue.Queue = _queue.Queue()
        ran_on: list[_threading.Thread] = []
        main_thread = _threading.current_thread()

        def _from_worker() -> None:
            try:
                future = ui_call(lambda v: (ran_on.append(_threading.current_thread()), v * 2)[1], 21)
                got.put(("ok", future.result(timeout=5)))
            except Exception as exc:  # noqa: BLE001
                got.put(("err", repr(exc)))

        _threading.Thread(target=_from_worker, daemon=True).start()
        kind, value = ("timeout", None)
        deadline = time.time() + 5
        while time.time() < deadline:
            app.processEvents()  # 投递要主线程处理事件循环
            try:
                kind, value = got.get(timeout=0.05)
                break
            except _queue.Empty:
                continue
        record(
            "ui/offthread-run-on-ui",
            kind == "ok" and value == 42 and bool(ran_on) and ran_on[0] is main_thread,
            f"{kind} value={value!r} thread={ran_on[0].name if ran_on else None}",
        )

        def _boom() -> None:
            raise RuntimeError("ui-call-boom")

        try:
            ui_call(_boom).result(timeout=5)
            record("ui/exception-to-future", False, "本应抛异常")
        except RuntimeError as exc:
            record("ui/exception-to-future", str(exc) == "ui-call-boom", str(exc))

        # 壳原语（Step S2）：窗口控制/状态/屏幕/拖动区
        record(
            "shell/caps",
            {"window.control", "window.screens", "window.frameless", "window.drag", "window.menu"}
            <= set(pyside6_host.caps())
            and not {"window.tray", "tray", "devtools"} & set(pyside6_host.caps()),
            f"caps={sorted(pyside6_host.caps())}",
        )
        state = pyside6_host.window_state("A")
        record(
            "shell/window-state",
            {"visible", "maximized", "fullscreen", "x", "y", "width", "height"} <= set(state),
            f"keys={sorted(state)}",
        )
        pyside6_host.window_control("A", "maximize")
        app.processEvents()
        maximized = pyside6_host.window_state("A")["maximized"]
        pyside6_host.window_control("A", "restore")
        app.processEvents()
        record(
            "shell/maximize-restore",
            maximized is True and pyside6_host.window_state("A")["maximized"] is False,
            f"maximized={maximized}",
        )
        pyside6_host.window_control("A", "fullscreen", on=True)
        app.processEvents()
        full = pyside6_host.window_state("A")["fullscreen"]
        pyside6_host.window_control("A", "fullscreen", on=False)
        app.processEvents()
        record(
            "shell/fullscreen",
            full is True and pyside6_host.window_state("A")["fullscreen"] is False,
            f"fullscreen={full}",
        )
        screens = pyside6_host.screens()
        record(
            "shell/screens",
            bool(screens) and screens[0]["width"] > 0 and isinstance(screens[0]["primary"], bool),
            f"screens={screens!r}",
        )
        # Step S3：壳原语补全（window.frameless / window.drag / window.menu / 关闭守卫）
        pyside6_host.set_drag_regions("A", [{"x": 0, "y": 0, "w": 200, "h": 30}])
        record(
            "shell/drag-regions",
            win_a._drag_regions == [{"x": 0.0, "y": 0.0, "w": 200.0, "h": 30.0}],
            f"{win_a._drag_regions!r}",
        )
        menu_events: list = []
        AxonEvent.add_listener("windowMenu", menu_events.append)
        win_a._emit_menu_selected("req-1", "na")
        record(
            "shell/menu-event",
            bool(menu_events)
            and menu_events[-1] == {"webName": "A", "requestId": "req-1", "id": "na"},
            f"events={menu_events!r}",
        )
        probe_window = pyside6_host.open_window("ShellProbe", f"{base}?web=ShellProbe")
        probe_window.resize(400, 300)
        probe_window.show()
        driver.wait(probe_window, "!!window.__ready")
        close_events: list = []
        AxonEvent.add_listener("windowCloseRequested", close_events.append)
        pyside6_host.window_control("ShellProbe", "close_guard", on=True)
        probe_window.close()
        app.processEvents()
        record(
            "shell/close-guard",
            "ShellProbe" in AxonGUI.windows()
            and any(e.get("webName") == "ShellProbe" for e in close_events),
            f"windows={AxonGUI.windows()} events={close_events!r}",
        )
        pyside6_host.window_control("ShellProbe", "confirm_close")
        deadline = time.time() + 5
        while time.time() < deadline and "ShellProbe" in AxonGUI.windows():
            app.processEvents()
            time.sleep(0.05)
        record(
            "shell/close-confirm",
            "ShellProbe" not in AxonGUI.windows(),
            f"windows={AxonGUI.windows()}",
        )

    except Exception:  # noqa: BLE001
        traceback.print_exc()
        record("harness/crashed", False, "见上面的栈")
    finally:
        win_a.close()
        app.processEvents()

    failed = [r for r in results if not r["ok"]]
    REPORT.write_text(
        json.dumps({"total": len(results), "failed": len(failed), "results": results},
                   ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"\n[multi] 共 {len(results)} 条, 失败 {len(failed)} 条 → {REPORT}")
    return len(failed)


if __name__ == "__main__":
    sys.exit(main())
