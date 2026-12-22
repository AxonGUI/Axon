#!/usr/bin/env python
"""axon:// 媒体 Range 验证台。

真 QWebEngine 里加载 `<video>`，它的 src 是 axon://（由 AxonAsset 从本地
WebM 文件提供），检查三件事：

1. 元数据能读出来（说明 206 / Content-Range 那条路是通的）；
2. `video.seekable` 覆盖整段（说明媒体栈知道总长度、能跳）;
3. 跳到 65% 之后 `currentTime` 落在目标附近（说明跳转真的生效，而不是
   停在 0 或者只读了开头一截）。

用法:
    hosts/python/.venv/bin/python hosts/python/tests/run_media_tests.py [--show]
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")
os.environ.setdefault(
    "QTWEBENGINE_CHROMIUM_FLAGS",
    "--no-sandbox --disable-gpu --disable-dev-shm-usage",
)

sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[0]))

from PySide6.QtCore import QTimer, QUrl  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from axon import AxonAsset  # noqa: E402
from axon.hosts.pyside6 import AxonGUI  # noqa: E402

from run_web_tests import start_server  # noqa: E402  （复用静态服务器）

WEB_DIR = HERE / "web"
MEDIA = WEB_DIR / "media" / "sample.webm"
REPORT = HERE / "last_media_report.json"
WEB_NAME = "media"


def main(argv: list[str]) -> int:
    show = "--show" in argv
    if not MEDIA.is_file():
        print(f"缺少测试视频: {MEDIA}", file=sys.stderr)
        return 1

    httpd = start_server(WEB_DIR)
    port = httpd.server_address[1]

    asset_url = AxonAsset.from_file(MEDIA, name="sample.webm", mime="video/webm")
    page_url = f"http://127.0.0.1:{port}/media.html?src={asset_url}"

    app = QApplication(sys.argv)
    view = AxonGUI(WEB_NAME, page_url)
    view.resize(900, 600)
    if show:
        view.show()

    handler = getattr(view.page().profile(), "_axon_asset_handler", None)
    result: dict = {"done": False, "value": None}

    def finish(value):
        result["value"] = value
        result["done"] = True
        app.quit()

    def poll(n: int = 0) -> None:
        if n > 120:  # 12 秒
            finish({"ok": False, "error": "timeout waiting for window.__media"})
            return

        def got(value):
            if value:
                try:
                    finish(json.loads(value))
                except json.JSONDecodeError:
                    finish({"ok": False, "error": f"无法解析: {value!r}"})
                return
            QTimer.singleShot(100, lambda: poll(n + 1))

        view.page().runJavaScript("window.__media", got)

    QTimer.singleShot(1500, lambda: poll())
    app.exec()

    value = result["value"] or {"ok": False, "error": "no result"}
    checks = [
        ("metadata", value.get("step", "init") != "init", str(value.get("duration"))),
        ("duration≈4s", abs(float(value.get("duration") or 0) - 4.0) < 0.6, str(value.get("duration"))),
        ("seekable 覆盖全段", value.get("seekableEnd") is not None
         and abs(float(value["seekableEnd"]) - float(value.get("duration") or 0)) < 0.2,
         f"end={value.get('seekableEnd')} dur={value.get('duration')}"),
        ("视频尺寸可读", int(value.get("videoWidth") or 0) > 0,
         f"{value.get('videoWidth')}x{value.get('videoHeight')}"),
        ("跳到 65% 生效", (value.get("seekDelta") if value.get("seekDelta") is not None else 99) <= 0.35,
         f"target={value.get('target')} got={value.get('currentTime')}"),
        ("seek 后能继续播", bool(value.get("framesAdvanced")), str(value.get("playedFrom"))),
        ("走了 Range 请求", bool(handler and handler.range_requests > 0),
         f"ranges={getattr(handler, 'range_requests', None)} served={getattr(handler, 'served', None)}"),
    ]

    raw = MEDIA.read_bytes()
    spec_to_range = {
        "bytes=0-99": (0, 100),
        "bytes=1000-1099": (1000, 100),
        "bytes=-50": (len(raw) - 50, 50),
    }
    oversize = value.get("oversize") or {}
    # Qt 把 job.fail(RequestFailed) 映射成 400：没有正文、进程也不崩，就是我们要的
    no_bytes = (not oversize.get("resolved")) or int(oversize.get("status") or 0) >= 400
    checks.append(
        (
            "越界区间被拒（不崩）",
            no_bytes and bool(handler and getattr(handler, "rejected_ranges", 0) == 1),
            f"fetch={oversize} rejected={getattr(handler, 'rejected_ranges', None)}",
        )
    )
    for item in value.get("ranges") or []:
        spec = item.get("spec")
        start, length = spec_to_range.get(spec, (0, 0))
        want = raw[start : start + length]
        ok = (
            item.get("status") == 206
            and item.get("len") == len(want)
            and item.get("first") == (want[0] if want else None)
            and item.get("last") == (want[-1] if want else None)
            and str(item.get("cr", "")).split(" ")[1].split("/")[0] == f"{start}-{start + len(want) - 1}"
        )
        checks.append(
            (
                f"Range {spec}",
                ok,
                f"status={item.get('status')} len={item.get('len')} cr={item.get('cr')}",
            )
        )
    if not value.get("ranges"):
        checks.append(("Range 切片", False, "页面没有返回 ranges"))

    failures = [name for name, ok, _ in checks if not ok]
    print()
    for name, ok, detail in checks:
        print(f"{'PASS' if ok else 'FAIL'}  {name:<18} {detail}")
    print()
    print(f"共 {len(checks)} 条, 失败 {len(failures)} 条")
    if not value.get("ok"):
        print(f"[media] JS 侧: {value}")

    REPORT.write_text(
        json.dumps(
            {
                "ok": not failures,
                "checks": [{"name": n, "ok": ok, "detail": d} for n, ok, d in checks],
                "page": value,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
