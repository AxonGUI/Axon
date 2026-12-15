#!/usr/bin/env python
"""Axon 接口验证台。

在真实的 QWebEngine + QWebChannel 里跑一套 JS 测试, 再在 Python 侧跑一套
Python -> JS 的测试, 最后汇总成一张表 + JSON 报告。

用法:
    core-py/.venv/bin/python core-py/tests/run_web_tests.py [--show] [--no-build]

--show 会把窗口显示出来（默认 offscreen 无头运行）。
--no-build 跳过 esbuild 打包, 直接用现有的 web/axon.bundle.js（Windows 无 node 环境用）。
"""

from __future__ import annotations

import functools
import http.server
import json
import os
import re
import socketserver
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")
os.environ.setdefault(
    "QTWEBENGINE_CHROMIUM_FLAGS",
    "--no-sandbox --disable-gpu --disable-dev-shm-usage --disable-software-rasterizer",
)

sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO / "core-py"))

from axon import Axon, AxonGUI, AxonMagicGUI, AxonStore, AxonController  # noqa: E402

import controllers as ctl  # noqa: E402
from host_backend import PyWebviewBackend, QtBackend  # noqa: E402

WEB_DIR = HERE / "web"
BUNDLE = WEB_DIR / "axon.bundle.js"
REPORT = HERE / "last_report.json"


def build_bundle() -> None:
    esbuild = REPO / "core-js" / "node_modules" / ".bin" / "esbuild"
    if not esbuild.exists():
        raise SystemExit(
            "缺少 esbuild: 先执行 `cd core-js && npm ci`（验证台需要它把 core-js 打成浏览器包）"
        )
    src = REPO / "core-js" / "lib" / "index.ts"
    print(f"[verifier] 打包 {src.relative_to(REPO)} -> {BUNDLE.relative_to(REPO)}")
    subprocess.run(
        [
            str(esbuild),
            str(src),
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


# --------------------------------------------------------------------------- #
# Python 侧测试（在后台线程跑, 主线程保持 Qt 事件循环运转）
# --------------------------------------------------------------------------- #
def python_tests() -> list[dict]:
    results: list[dict] = []

    def record(name, fn, expected=None, snippet=None, expect_exc=None):
        try:
            value = fn()
            if expect_exc is not None:
                results.append(
                    {"name": name, "ok": False, "detail": f"本应抛 {expect_exc}, 却返回 {value!r}"}
                )
                return
            if snippet is not None:
                ok = snippet in str(value)
            elif expected is not None:
                ok = value == expected
            else:
                ok = True
            detail = "" if ok else f"期望 {expected!r}, 实际 {value!r}"
            results.append({"name": name, "ok": ok, "detail": detail})
        except Exception as exc:  # noqa: BLE001
            if expect_exc is not None and isinstance(exc, expect_exc):
                ok = snippet is None or snippet in str(exc)
                results.append(
                    {
                        "name": name,
                        "ok": ok,
                        "detail": "" if ok else f"异常信息里没有 {snippet!r}: {exc}",
                    }
                )
                return
            results.append({"name": name, "ok": False, "detail": f"{type(exc).__name__}: {exc}"})

    web = ctl.TEST_WEB

    # 1. 语法糖不再递归（旧版 JSController.__init__ 直接 RecursionError）
    record("py/sugar_no_recursion", lambda: type(Axon(web).JSBridge).__name__, "JSController")
    # 2. 同步读属性
    record("py/getVar_sync", lambda: Axon(web).JSBridge.label.get(5), "bridge")
    # 3. 同步调用 JS 方法
    record("py/call_sync", lambda: Axon(web).JSBridge.add(2, 3).result(5), 5)
    # 4. await 属性（旧版 __await__ 返回非迭代器 -> TypeError）
    def await_property():
        import asyncio

        async def main():
            return await Axon(web).JSBridge.value

        return asyncio.run(main())

    record("py/await_property", await_property, 99)
    # 5. await 方法
    def await_call():
        import asyncio

        async def main():
            return await Axon(web).JSBridge.asyncEcho("z")

        return asyncio.run(main())

    record("py/await_call", await_call, 'js-async:["z"]')
    # 5b. 异常层级：TimeoutError 能接住超时，AxonError 能接住全部
    from axon import AxonError, AxonTimeoutError, JSRuntimeError

    def error_hierarchy():
        try:
            raise AxonTimeoutError("t")
        except TimeoutError as exc:  # 内置 TimeoutError 也要能接住
            first = type(exc).__name__
        try:
            raise JSRuntimeError("js")
        except AxonError as exc:
            second = type(exc).__name__
        return {"timeout": first, "js": second}

    record(
        "py/error_hierarchy",
        error_hierarchy,
        expected={"timeout": "AxonTimeoutError", "js": "JSRuntimeError"},
    )
    # 6. 不存在的 web 要给出明确错误（AxonNotConnectedError）
    from axon import AxonNotConnectedError

    record(
        "py/web_not_found",
        lambda: Axon("nope").X.f().result(2),
        snippet="not found",
        expect_exc=AxonNotConnectedError,
    )
    # 7. 多 web 装饰器（旧版 return 在 for 里, 只注册第一个）
    from axon.AxonJSCallHandler import AxonController as _AC
    from axon.AxonJSCallHandler import controllerClassDict

    def multi_web():
        keys = [k for k in ("multiA", "multiB") if "MultiWebController" in controllerClassDict[k]]
        return keys

    record("py/multi_web_decorator", multi_web, ["multiA", "multiB"])
    # 8. AxonMagicGUI 投递到 Qt 主线程
    from PySide6.QtCore import QThread
    from PySide6.QtWidgets import QApplication

    record(
        "py/magic_gui_main_thread",
        lambda: AxonMagicGUI.run(lambda: QThread.currentThread() is QApplication.instance().thread()).result(5),
        True,
    )
    # 9. store 在 Python 侧写入（旧版 value 是普通字段, 改值不会通知 JS）
    def store_write():
        ctl.store.prop("k3").set("py-direct")
        return ctl.store.prop("k3").get()

    record("py/store_set", store_write, "py-direct")
    # 10. shared store 的 web_names 可迭代（旧版是 dict_keys, add_web 会 AttributeError）
    record(
        "py/shared_store_web_names",
        lambda: sorted(AxonStore.shared.web_names),
        sorted(["testWeb"]),
    )
    # 11. broadcast
    record(
        "py/broadcast",
        lambda: [f.result(5) for f in Axon.broadcast.JSBridge.echo("b")],
        ['js-echo:["b"]'],
    )
    # 12b. store 便捷方法: store.get/set 等价于 store.prop().get()/set()
    def store_shortcut():
        ctl.store.set("k6", "shortcut")
        return ctl.store.get("k6")

    record("py/store_get_set_shortcut", store_shortcut, "shortcut")
    # 12. store 描述符 API 与 JS 对齐
    record(
        "py/store_prop_api",
        lambda: (ctl.store.prop("k3").get(), ctl.store.prop("k3").set("x"), ctl.store.prop("k3").get()),
        ("py-direct", None, "x"),
    )
    # ---- 资产自动回收 ----
    def ttl_case():
        from axon import AxonAsset

        AxonAsset.clear()
        old_ttl = AxonAsset._settings["ttl"]
        try:
            AxonAsset.configure(ttl=0.05)
            for i in range(3):
                AxonAsset.from_bytes(b"x" * 10, name=f"t{i}.bin")
            before = AxonAsset.count()
            time.sleep(0.12)
            removed = AxonAsset.sweep()
            return f"{before}->{AxonAsset.count()} removed={removed}"
        finally:
            AxonAsset.configure(ttl=old_ttl)
            AxonAsset.clear()

    record("asset/ttl_自动回收", ttl_case, snippet="3->0")

    def budget_case():
        from axon import AxonAsset

        AxonAsset.clear()
        old = AxonAsset._settings["budget"]
        try:
            AxonAsset.configure(budget=1 << 20)  # 1MB
            small = AxonAsset.from_bytes(b"a" * 100, name="small.bin")
            big = AxonAsset.from_bytes(b"b" * (2 << 20), name="big.bin")  # 2MB，超预算
            alive_small = AxonAsset.lookup(small) is not None
            alive_big = AxonAsset.lookup(big) is not None
            return f"small={alive_small} big={alive_big} count={AxonAsset.count()}"
        finally:
            AxonAsset.configure(budget=old)
            AxonAsset.clear()

    record("asset/预算自动淘汰", budget_case, snippet="big=False")

    # ---- 编解码与握手：AxonCodec.ts / AxonCodec.py 是两份实现，必须逐条对上 ----
    # 大字符串能通不代表压缩真的发生了（不解压也能通），所以这里分开验：
    # ①握手是否真开 ②压缩块是否真发出 ③键名撞标记是否不被误解压 ④关掉握手是否不压
    import base64

    from axon.AxonCodec import GZ_THRESHOLD
    from axon.AxonJSCallHandler import AxonJSCallHandler as _handler_cls

    record(
        "codec/handshake_on",
        lambda: getattr(AxonGUI.get_web(web), "_js_codec", None),
        True,
    )

    def protocol_version_parity() -> str:
        """两端的协议版本常量必须同值。

        版本号就是「握手该怎么读」的说明：前端读到 0 表示对面是老后端，
        只按 5.8.3 的老规矩走（不压缩）。两个数字写在不同语言里，必须对得上。
        """
        from axon.AxonEnv import PROTOCOL_VERSION as PY_VERSION

        js_text = (REPO / "core-js" / "lib" / "AxonCodec.ts").read_text(encoding="utf-8")
        found = re.search(r"export const PROTOCOL_VERSION\s*=\s*(\d+);", js_text)
        if found is None:
            return "core-js/lib/AxonCodec.ts 里找不到 PROTOCOL_VERSION"
        js_version = int(found.group(1))
        if js_version != PY_VERSION:
            return f"Python {PY_VERSION} / JS {js_version}"
        return "ok"

    record("protocol/version_parity", protocol_version_parity, "ok")

    def js2py_return_intact() -> str:
        """JS 方法的大返回值必须原样到达。

        这个方向现在也会压缩（JS `AxonPYCallHandler.callback` 发前 encode，
        Python `AxonPYCall.returnReceiver` 收后 decode，靠后端
        `supports_codec_ret` 能力位开启）。断言仍是「原样到达」：漏了 decode
        会收到 `{"__axon_gz": ...}` 字典，类型检查就红。
        """
        size = GZ_THRESHOLD + 1024
        text = Axon(web).JSBridge.bigText(size).result(10)
        if not isinstance(text, str):
            return f"类型不对: {type(text).__name__}"
        if len(text) != size:
            return f"长度不对: {len(text)} != {size}"
        return "intact" if set(text) == {"x"} else "内容不对"

    record("codec/js2py_return_intact", js2py_return_intact, expected="intact")

    def py2js_large_arg() -> str:
        """Python→JS 传大参数：JS 侧必须收到字符串，不是压缩块。

        `AxonPYCall._call` 在 `_js_codec` 为真时会把 ≥256KB 的 str 压成
        `{"__axon_gz": ...}`，JS 侧 `AxonPYCallHandler.onCall` 不解回来就会把
        一个字典当参数交给用户函数。
        """
        size = GZ_THRESHOLD + 1024
        got = Axon(web).JSBridge.echoType("x" * size).result(10)
        return got if isinstance(got, str) else f"非字符串: {type(got).__name__}"

    record(
        "codec/py2js_large_arg",
        py2js_large_arg,
        expected=f"string|{GZ_THRESHOLD + 1024}",
    )

    def guard_handshake() -> dict:
        big = "x" * (GZ_THRESHOLD + 1024)
        target = AxonGUI.get_web(web)
        saved = target._js_codec
        try:
            target._js_codec = True
            on = _handler_cls._outbound(web, big)
            target._js_codec = False
            off = _handler_cls._outbound(web, big)
        finally:
            target._js_codec = saved
        return {
            "on": isinstance(on, dict) and isinstance(on.get("__axon_gz"), str),
            "off_unchanged": off == big,
        }

    record(
        "codec/guard_handshake",
        guard_handshake,
        expected={"on": True, "off_unchanged": True},
    )

    def codec_edge_cases() -> dict:
        """阈值以下不压；压不动的（压完仍 >= 90%）也原样返回。"""
        target = AxonGUI.get_web(web)
        saved = target._js_codec
        try:
            target._js_codec = True
            below = _handler_cls._outbound(web, "y" * (GZ_THRESHOLD - 1))
            noisy = base64.b64encode(os.urandom(GZ_THRESHOLD * 3 // 4)).decode("ascii")
            packed = _handler_cls._outbound(web, noisy)
        finally:
            target._js_codec = saved
        return {
            "below_threshold_plain": isinstance(below, str),
            "incompressible_plain": packed == noisy,
        }

    record(
        "codec/threshold_and_ratio",
        codec_edge_cases,
        expected={"below_threshold_plain": True, "incompressible_plain": True},
    )

    def const_parity() -> dict:
        """两份 AxonCodec 的常量必须逐字对上：阈值、压缩比、两个标记键。

        这是**源码级**对照，不是行为测试：`AxonCodec.ts` 与 `AxonCodec.py`
        各写死一份数字，只改一边时两侧的行为断言都可能照过（上面
        `threshold_and_ratio` 读的是 Python 自己的常量），所以这里直接比源码。
        """
        import re

        from axon.AxonCodec import MIN_RATIO, _ESC_KEY, _GZ_KEY

        ts = (REPO / "core-js" / "lib" / "AxonCodec.ts").read_text(encoding="utf-8")

        def ts_number(name: str) -> float | None:
            m = re.search(
                rf"\b{name}\s*=\s*(\d+(?:\.\d+)?(?:\s*\*\s*\d+(?:\.\d+)?)*)", ts
            )
            if not m:
                return None
            try:
                value = 1.0
                for part in re.split(r"\s*\*\s*", m.group(1)):
                    value *= float(part)
                return value
            except ValueError:
                return None

        def ts_string(name: str) -> str | None:
            m = re.search(rf'\b{name}\s*=\s*"([^"]+)"', ts)
            return m.group(1) if m else None

        return {
            "threshold": ts_number("GZ_THRESHOLD") == float(GZ_THRESHOLD),
            "ratio": ts_number("MIN_RATIO") == float(MIN_RATIO),
            "gz_key": ts_string("GZ_KEY") == _GZ_KEY,
            "esc_key": ts_string("ESC_KEY") == _ESC_KEY,
        }

    record(
        "codec/const_parity",
        const_parity,
        expected={"threshold": True, "ratio": True, "gz_key": True, "esc_key": True},
    )

    def installed_matches_source() -> str:
        """跑这套断言的 axon-gui 必须是这一份源码。

        venv 停在旧 editable 安装时（例如源码已到 5.8.4、site-packages 还是
        5.8.3），验证台照样全绿——测的是旧代码。这个坑本仓真踩过。
        """
        import importlib.metadata as md
        import re

        text = (REPO / "core-py" / "pyproject.toml").read_text(encoding="utf-8")
        m = re.search(r'^version\s*=\s*"([^"]+)"', text, re.M)
        source = m.group(1) if m else "?"
        installed = md.version("axon-gui")
        return "match" if installed == source else f"以 {installed} 在跑, 源码是 {source}"

    record("env/installed_matches_source", installed_matches_source, expected="match")

    # ---- 协议形状：每一种 JSCallType 都得有往返断言 ----
    # 5.8.5 修的 bug 是「新增/漏掉一条返回路径」的典型：前端对所有 resolve 都 decode，
    # 后端只有方法调用 encode，`get` 分支自己发值就漏了。这里把「有哪些 type」钉在
    # core-js 的源码上，并要求每个 type 都声明它由哪条断言覆盖往返 —— 以后 `JSCallType`
    # 多出一个成员而没人加断言，这条就红。
    _TYPE_COVERAGE = {
        # type: (是否产出返回值, 覆盖往返的断言名)
        "call": (True, ("codec/escape_py2js", "codec/js2py_return_intact")),
        "get": (True, ("codec/getvar_big_prop", "codec/getvar_escaped_prop")),
        "set": (False, ("js2py/setVar",)),  # 写后读回：set 本身 resolve None
    }

    def type_matrix() -> str:
        import re

        src = (REPO / "core-js" / "lib" / "AxonJSCall.ts").read_text(encoding="utf-8")
        m = re.search(r"type JSCallType\s*=\s*([^;]+);", src)
        if not m:
            return "源码里找不到 JSCallType 声明"
        declared = re.findall(r'"([a-z_]+)"', m.group(1))
        missing = [t for t in declared if t not in _TYPE_COVERAGE]
        extra = [t for t in _TYPE_COVERAGE if t not in declared]
        if missing:
            return f"这些 type 没有往返断言: {missing}"
        if extra:
            return f"断言表里有源码已不存在的 type: {extra}"
        # 断言名必须真的出现在测试源码里（改名/删掉就红，别让映射表变成孤儿）
        haystack = (REPO / "core-py" / "tests" / "run_web_tests.py").read_text(
            encoding="utf-8"
        ) + (REPO / "core-py" / "tests" / "web" / "tests.js").read_text(encoding="utf-8")
        orphan = [
            name
            for _produces, names in _TYPE_COVERAGE.values()
            for name in names
            if name not in haystack or haystack.count(f'"{name}"') == 0
        ]
        if orphan:
            return f"这些断言名在测试源码里不存在: {orphan}"
        return f"ok@{len(declared)}"

    record("protocol/type_matrix", type_matrix, expected=f"ok@{len(_TYPE_COVERAGE)}")

    return results


# --------------------------------------------------------------------------- #
def main() -> int:
    show = "--show" in sys.argv
    skip_build = "--no-build" in sys.argv  # Windows 等无 esbuild 环境用现成 bundle
    if not show:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
    if not skip_build:
        build_bundle()
    elif not BUNDLE.is_file():
        print(f"缺少 {BUNDLE}, 先在有 esbuild 的环境里构建", file=sys.stderr)
        return 1

    httpd = start_server(WEB_DIR)
    port = httpd.server_address[1]
    host_name = "qt"
    for i, arg in enumerate(sys.argv):
        if arg == "--host" and i + 1 < len(sys.argv):
            host_name = sys.argv[i + 1]
    page = "index.html" if host_name == "qt" else "index_pywebview.html"
    url = f"http://127.0.0.1:{port}/{page}"
    if os.environ.get("AXON_REMOTE_MULTI"):
        url += "?multi=1"

    backend = QtBackend(url) if host_name == "qt" else PyWebviewBackend(url)
    report_mode = host_name != "qt"

    state: dict = {"js": None, "py": None, "final": None, "phase": "boot"}

    def js(callback, script):
        backend.eval_js(script, callback)

    def quit_now():
        if state["phase"] != "done":
            state["phase"] = "done"
            backend.quit()

    def finish(value):
        state["final"] = value
        quit_now()

    def phase_final():
        state["phase"] = "final"
        if report_mode:
            finish(json.dumps(state.get("final_obj") or {}))
            return
        js(
            finish,
            "JSON.stringify({"
            "k3: (window.__AxonStore.AxonStoreMap.get('teststore')||{prop:()=>({get:()=>null})})"
            ".prop('k3').get(),"
            " caps: AxonLib.Axon.caps,"
            " storeCount: window.__AxonStore.AxonStoreMap.size,"
            " bridgeValue: window.__bridge ? window.__bridge.value : null"
            "})",
        )

    def poll_py():
        if state["py"] is None:
            backend.call_later(100, poll_py)
        else:
            phase_final()

    def start_py():
        state["phase"] = "py"
        threading.Thread(
            target=lambda: state.__setitem__("py", python_tests()), daemon=True
        ).start()
        backend.call_later(100, poll_py)

    def store_js(value):
        try:
            state["js"] = json.loads(value) if value else []
        except Exception:  # noqa: BLE001
            state["js"] = [
                {"name": "js/report", "ok": False, "detail": f"无法解析 JS 结果: {value!r}"}
            ]
        start_py()

    def on_done_check(done):
        if done:
            js(store_js, "JSON.stringify(window.__results)")
        else:
            backend.call_later(200, tick)

    def consume_report(payload):
        try:
            data = json.loads(payload)
        except Exception:  # noqa: BLE001
            data = {}
        state["js"] = data.get("results") or []
        state["final_obj"] = {
            "k3": data.get("k3"),
            "caps": data.get("caps"),
            "storeCount": data.get("storeCount", 0),
            "bridgeValue": data.get("bridgeValue"),
        }
        start_py()

    def tick():
        if state["phase"] != "loaded":
            backend.call_later(200, tick)
            return
        if report_mode:
            payload = backend.take_report()
            if payload is None:
                backend.call_later(200, tick)
                return
            consume_report(payload)
            return
        js(on_done_check, "window.__done === true")

    def on_load(ok):
        if not ok:
            state["js"] = [{"name": "js/load", "ok": False, "detail": "页面加载失败"}]
            state["phase"] = "loaded"
            quit_now()
            return
        state["phase"] = "loaded"
        backend.call_later(400, tick)

    backend.start(on_load)
    if show:
        backend.show()

    def watchdog():
        if state["phase"] != "done":
            print("[verifier] 超时退出")
            state["js"] = state["js"] or []
            state["py"] = state["py"] or []
            quit_now()

    backend.call_later(90000, watchdog)
    backend.run()

    js_results = state["js"] or []
    py_results = state["py"] or []
    final = None
    if state["final"]:
        try:
            final = json.loads(state["final"])
        except Exception:  # noqa: BLE001
            final = None
    if final is not None:
        caps = final.get("caps")
        need, forbid = backend.expected_caps()
        py_results = py_results + [
            {
                "name": "caps/visible_in_js",
                "ok": isinstance(caps, list)
                and all(c in caps for c in need)
                and not any(c in caps for c in forbid),
                "detail": f"JS 读到 Axon.caps = {caps!r}",
            },
            {
                "name": "py/store_set_visible_in_js",
                "ok": final.get("k3") in ("x", "py-direct"),
                "detail": f"JS 看到 k3 = {final.get('k3')!r}, bridgeValue = {final.get('bridgeValue')!r}",
            }
        ]

    if host_name != "qt":
        # AxonMagicGUI 是 Qt 宿主专属的投递路径，其他宿主上不存在
        py_results = [r for r in py_results if not r["name"].startswith("py/magic_gui")]
    if not js_results and not py_results:
        print("[verifier] 没有收到任何断言结果（页面没起来？）", file=sys.stderr)
        return 1
    all_results = js_results + py_results
    width = max((len(r["name"]) for r in all_results), default=10)
    print("\n" + "=" * (width + 40))
    for r in all_results:
        mark = "PASS" if r["ok"] else "FAIL"
        print(f"[{mark}] {r['name'].ljust(width)}  {r['detail']}")
    failed = [r for r in all_results if not r["ok"]]
    print("=" * (width + 40))
    print(f"共 {len(all_results)} 条, 失败 {len(failed)} 条")

    report = {
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "url": url,
        "results": all_results,
        "failed": len(failed),
    }
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"报告: {REPORT.relative_to(REPO)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
