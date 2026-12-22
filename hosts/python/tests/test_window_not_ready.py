"""未就绪窗口的调用语义（三宿主统一）：立即失败、文案写清原因。

    python -m unittest discover -s hosts/python/tests -p "test_*.py"
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from axon import AxonCross  # noqa: E402
from axon.AxonError import AxonWindowNotReadyError  # noqa: E402
from axon.hosts.pyside6 import AxonGUI  # noqa: E402
from axon.AxonPYCall import call  # noqa: E402


class _Channel:
    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.onCallSignal = SimpleNamespace(emit=self.sent.append)


class _FakeWeb:
    def __init__(self, ready: bool) -> None:
        self._js_ready = ready
        self._js_codec = False
        self.channel = _Channel()

    def get_channel(self, name: str) -> _Channel:
        assert name == "AxonPYCall"
        return self.channel


class WindowNotReadyTests(unittest.TestCase):
    def tearDown(self) -> None:
        AxonGUI.instance_dict.pop("FakeNotReady", None)
        AxonGUI.instance_dict.pop("FakeReady", None)

    def test_not_ready_window_fails_fast(self) -> None:
        fake = _FakeWeb(ready=False)
        AxonGUI.instance_dict["FakeNotReady"] = fake  # type: ignore[assignment]
        future = call("FakeNotReady", "Node", "who")
        self.assertTrue(future.done())
        err = future.exception()
        self.assertIsInstance(err, AxonWindowNotReadyError)
        self.assertEqual(err.code, "WINDOW_NOT_READY")
        self.assertEqual(
            str(err), "窗口 `FakeNotReady` 还没有就绪（页面还没有完成 AxonInit）"
        )
        self.assertEqual(fake.channel.sent, [])

    def test_ready_window_is_sent(self) -> None:
        fake = _FakeWeb(ready=True)
        AxonGUI.instance_dict["FakeReady"] = fake  # type: ignore[assignment]
        future = call("FakeReady", "Node", "who", timeout=50)
        self.assertFalse(future.done())
        self.assertEqual(len(fake.channel.sent), 1)
        self.assertEqual(fake.channel.sent[0]["prop"], "who")

    def test_broadcast_reports_not_ready_per_window(self) -> None:
        ready = _FakeWeb(ready=True)
        not_ready = _FakeWeb(ready=False)
        AxonGUI.instance_dict["FakeReady"] = ready  # type: ignore[assignment]
        AxonGUI.instance_dict["FakeNotReady"] = not_ready  # type: ignore[assignment]
        futures = AxonCross.broadcast("Node", "who", timeout=0)
        results = {item["web"]: item for item in AxonCross.results(futures)}
        self.assertEqual(
            results["FakeNotReady"],
            {
                "web": "FakeNotReady",
                "ok": False,
                "error": "AxonWindowNotReadyError: 窗口 `FakeNotReady` 还没有就绪（页面还没有完成 AxonInit）",
            },
        )
        self.assertFalse(results["FakeReady"]["ok"])  # 超时（没有回包）

    def test_emit_skips_not_ready_windows(self) -> None:
        ready = _FakeWeb(ready=True)
        not_ready = _FakeWeb(ready=False)
        AxonGUI.instance_dict["FakeReady"] = ready  # type: ignore[assignment]
        AxonGUI.instance_dict["FakeNotReady"] = not_ready  # type: ignore[assignment]
        futures = AxonCross.emit("evt", 1)
        self.assertEqual(len(futures), 1)
        self.assertEqual(len(ready.channel.sent), 1)
        self.assertEqual(not_ready.channel.sent, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
