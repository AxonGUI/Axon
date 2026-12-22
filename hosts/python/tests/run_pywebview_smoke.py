"""pywebview 真实 WebKitGTK 端到端冒烟（S4c-3）。

需要 GUI 环境；CI 上用 xvfb-run 跑。本机（无 GTK/display）不跑。

链路：

    前端 AxonLib 正常引导（setTransport → AxonInit → Axon.Ctl 代理）
      → window.pywebview.api.axon_handle(json)
      → AxonBridge（真实分派到 Python 控制器）
      → window.__axonSignal("reply", json)（evaluate_js 推回）
      → transport 的 reply 回调

断言五条（含 Python → JS 回程）：通道 connected；Echo.add(2, 3) 回 5；属性 Echo.x 读到 1；
未知控制器 Missing.x 的 rejection 带 "not found"；Python 侧 `bridge.call_js("JsEcho","add",[40,2])` 回 42。
退出码 0/1，最后一行打印 `PASS n/n` / `FAIL n/n`。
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
from pathlib import Path

HERE = Path(__file__).resolve().parent
FROZEN = getattr(sys, "frozen", False)
# PyInstaller 打包后资源在 _MEIPASS/web；源码树里在 tests/web。
WEB_DIR = Path(getattr(sys, "_MEIPASS", str(HERE))) / "web"
BUNDLE = WEB_DIR / "axon.bundle.js"


class Echo:
    def __init__(self) -> None:
        self.x = 1

    def add(self, a: int, b: int) -> int:
        return a + b

    def echo(self, s: str) -> str:
        return s


def build_bundle() -> None:
    name = "esbuild.cmd" if os.name == "nt" else "esbuild"
    esbuild = HERE.parent.parent / "core-js" / "node_modules" / ".bin" / name
    if not esbuild.exists():
        raise SystemExit("缺少 esbuild: 先在 core-js 执行 npm ci")
    subprocess.run(
        [
            str(esbuild),
            str(HERE.parent.parent / "core-js" / "lib" / "index.ts"),
            "--bundle",
            "--format=iife",
            "--global-name=AxonLib",
            "--target=es2022",
            "--log-level=warning",
            f"--outfile={BUNDLE}",
        ],
        check=True,
    )


def serve(directory: Path):
    socketserver.TCPServer.allow_reuse_address = True
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(directory))
    server = socketserver.TCPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, server.server_address[1]


def main() -> int:
    # Windows 控制台默认 cp1252，中文提示会 UnicodeEncodeError。
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if "--build-only" in sys.argv:
        build_bundle()
        return 0
    try:
        import webview
    except Exception as exc:  # noqa: BLE001 - 环境缺失要给出明确原因
        print(f"SKIP: 无法导入 pywebview（{exc}）")
        return 1

    from axon.hosts.pywebview import PyWebviewHost

    if not FROZEN:
        build_bundle()
    server, port = serve(WEB_DIR)
    url = f"http://127.0.0.1:{port}/pywebview_host.html"
    host = PyWebviewHost()
    host.register_controller(Echo())
    window = host.open_window("main", url)
    bridge = host._bridges["main"]
    outcome: dict[str, object] = {}

    def driver() -> None:
        try:
            window.events.loaded.wait(20)
            deadline = time.time() + 20
            result = None
            while time.time() < deadline:
                result = window.evaluate_js("window.__axonSmokeResult || null")
                if result:
                    break
                time.sleep(0.2)
            outcome["result"] = result
            if result and not result.get("error"):
                # Python → JS：调页面里注册的 JsEcho.add(40, 2)
                outcome["js"] = bridge.call_js("JsEcho", "add", [40, 2])
                # 跨窗口：第二个窗口必须在 start() 之后建（pywebview 的 main
                # window 就绪判定只看 start 时已有的窗口）。
                second = host.open_window(
                    "second", f"http://127.0.0.1:{port}/pywebview_second.html"
                )
                deadline = time.time() + 30
                while time.time() < deadline:
                    if second.evaluate_js("window.__axonSecondReady === true"):
                        break
                    time.sleep(0.2)
                window.evaluate_js("window.__crossRequest = true")
                while time.time() < deadline:
                    cross = window.evaluate_js("window.__crossResult || null")
                    if cross:
                        outcome["cross"] = cross
                        break
                    time.sleep(0.2)
                # 内核 → 指定窗口的 JS（store 同步走同一条通道）
                from axon.AxonPYCall import call as axon_call

                try:
                    routed = axon_call("second", "JsEcho", "add", [5, 6]).result(
                        timeout=10
                    )
                except Exception as exc:  # noqa: BLE001
                    routed = f"{type(exc).__name__}: {exc}"
                outcome["routed"] = routed
                # store：Python 写一次，两个窗口都该读到
                from axon.AxonStore import AxonStore

                store = AxonStore("smoke", "main", "second")
                store.prop("k").set(42)
                time.sleep(0.8)
                expr = (
                    '(window.__axonStoreProbe = (AxonLib.AxonStore.AxonStoreMap.get("smoke")'
                    ' ? AxonLib.AxonStore.AxonStoreMap.get("smoke").get("k") : null))'
                )
                outcome["store_main"] = window.evaluate_js(expr)
                outcome["store_second"] = second.evaluate_js(expr)
                # 关掉 second，main 应该收到 windowClosed 事件
                second.destroy()
                while time.time() < deadline:
                    event = window.evaluate_js("window.__lastEvent || null")
                    if event:
                        outcome["event"] = event
                        break
                    time.sleep(0.2)
        except Exception as exc:  # noqa: BLE001
            outcome["error"] = str(exc)
        finally:
            window.destroy()

    if sys.platform == "win32":
        gui = "edgechromium"
    elif sys.platform == "darwin":
        gui = "cocoa"
    else:
        gui = "gtk"
    webview.start(driver, gui=gui)
    server.shutdown()

    result = outcome.get("result")
    if outcome.get("error"):
        print(f"FAIL: driver 异常: {outcome['error']}")
        return 1
    if not isinstance(result, dict) or "add" not in result:
        print(f"FAIL: 页面没有回包: {result}")
        return 1

    checks = [
        ("connected", result.get("connected") is True, result.get("connected")),
        (
            "caps_frameless",
            "window.frameless" in (result.get("caps") or []),
            result.get("caps"),
        ),
        ("add", result.get("add") == 5, result.get("add")),
        ("prop", result.get("prop") == 1, result.get("prop")),
        (
            "missing",
            "not found" in str(result.get("missing") or ""),
            result.get("missing"),
        ),
        ("py2js", outcome.get("js") == 42, outcome.get("js")),
        ("big", result.get("bigLen") == 1_000_000, result.get("bigLen")),
        ("codec_in", bridge.stats["in_compressed"] is True, bridge.stats["in_compressed"]),
        ("codec_out", bridge.stats["out_compressed"] is True, bridge.stats["out_compressed"]),
        (
            "cross_windows",
            sorted(((outcome.get("cross") or {}).get("names")) or []) == ["main", "second"],
            outcome.get("cross"),
        ),
        (
            "cross_call",
            ((outcome.get("cross") or {}).get("value")) == 5,
            outcome.get("cross"),
        ),
        ("py2js_second", outcome.get("routed") == 11, outcome.get("routed")),
        ("store_main", outcome.get("store_main") == 42, outcome.get("store_main")),
        ("store_second", outcome.get("store_second") == 42, outcome.get("store_second")),
        (
            "window_closed_event",
            ((outcome.get("event") or {}).get("name")) == "windowClosed",
            outcome.get("event"),
        ),
    ]
    passed = sum(1 for _, ok, _ in checks if ok)
    failed = len(checks) - passed
    for name, ok, value in checks:
        if not ok:
            print(f"FAIL {name}: {value!r}")

    print(f"{'PASS' if failed == 0 else 'FAIL'} {passed}/{passed + failed}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    os.environ.setdefault("WEBKIT_DISABLE_COMPOSITING_MODE", "1")
    os.environ.setdefault("WEBKIT_DISABLE_DMABUF_RENDERER", "1")
    sys.exit(main())
