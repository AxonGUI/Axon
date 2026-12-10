"""pywebview 真实 WebKitGTK 端到端冒烟（S4c-3）。

需要 GUI 环境；CI 上用 xvfb-run 跑。本机（无 GTK/display）不跑。

链路：

    页面里的 PyWebviewTransport
      → window.pywebview.api.axon_handle(json)
      → AxonBridge（真实分派到 Python 控制器）
      → window.__axonSignal("reply", json)（evaluate_js 推回）
      → transport 的 reply 回调

断言两条：Echo.add(2, 3) 回 5；未知控制器回 reject 且带 "not found"。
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
WEB_DIR = HERE / "web"
BUNDLE = WEB_DIR / "axon.bundle.js"


class Echo:
    def __init__(self) -> None:
        self.x = 1

    def add(self, a: int, b: int) -> int:
        return a + b

    def echo(self, s: str) -> str:
        return s


def build_bundle() -> None:
    esbuild = HERE.parent.parent / "core-js" / "node_modules" / ".bin" / "esbuild"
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
    try:
        import webview
    except Exception as exc:  # noqa: BLE001 - 环境缺失要给出明确原因
        print(f"SKIP: 无法导入 pywebview（{exc}）")
        return 1

    from axon.hosts.pywebview import AxonBridge

    build_bundle()
    server, port = serve(WEB_DIR)
    url = f"http://127.0.0.1:{port}/pywebview_host.html"
    held: dict[str, object] = {}

    def push(web_name: str, kind: str, payload: str) -> None:
        win = held["window"]
        win.evaluate_js(  # type: ignore[union-attr]
            f"window.__axonSignal({json.dumps(kind)}, {json.dumps(payload)})"
        )

    bridge = AxonBridge({"Echo": Echo()}, push, "main")
    window = webview.create_window("axon smoke", url, js_api=bridge)
    held["window"] = window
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
        except Exception as exc:  # noqa: BLE001
            outcome["error"] = str(exc)
        finally:
            window.destroy()

    webview.start(driver, gui="gtk")
    server.shutdown()

    result = outcome.get("result")
    if outcome.get("error"):
        print(f"FAIL: driver 异常: {outcome['error']}")
        return 1
    if not isinstance(result, dict) or "replies" not in result:
        print(f"FAIL: 页面没有回包: {result}")
        return 1

    by_id = {r[0]: r for r in result["replies"]}
    passed = 0
    failed = 0

    add = by_id.get("c1")
    if add and add[1] == "resolve" and add[2] == 5:
        passed += 1
    else:
        failed += 1
        print(f"FAIL add: {add}")

    missing = by_id.get("c2")
    if missing and missing[1] == "reject" and "not found" in str(missing[2]):
        passed += 1
    else:
        failed += 1
        print(f"FAIL missing: {missing}")

    print(f"{'PASS' if failed == 0 else 'FAIL'} {passed}/{passed + failed}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    os.environ.setdefault("WEBKIT_DISABLE_COMPOSITING_MODE", "1")
    os.environ.setdefault("WEBKIT_DISABLE_DMABUF_RENDERER", "1")
    sys.exit(main())
