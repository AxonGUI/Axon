"""宿主能力表的契约（不需要 GTK / 真窗口）。

这条测试盯的是「宿主声明的 caps」与「宿主实际行为」之间的漂移：
- 能力词表只有一份（新增能力必须同时改这里和文档矩阵）；
- 两个宿主的集合与本文件写死的期望**精确相等**——加/删能力会红，
  逼着改的人回来更新测试与文档；
- 声明为不支持的操作必须抛 ``AxonCapabilityError``，不能静默 no-op。

用法：`uv run python tests/run_host_caps_tests.py`
"""

from __future__ import annotations

import sys
import traceback

from axon.AxonError import AxonCapabilityError, AxonNotConnectedError
from axon.hosts.pywebview import PyWebviewHost
from axon.hosts.pywebview import _PYWEBVIEW_CAPS  # noqa: PLC2701 - 就是要盯住这份常量
from axon.hosts.pyside6 import PYSIDE6_CAPS, Pyside6Host


# 能力词表：设计文档 host-protocol.md §2 的 caps 段。新增能力先加这里。
VOCAB = frozenset(
    {
        "codec",
        "window.multi",
        "window.control",
        "window.screens",
        "window.frameless",
        "window.drag",
        "window.menu",
        "scheme.range",
        "renderCrash",
        "asset",
        "tray",
    }
)

# 两个宿主的期望集合：改 caps 必须同时改这一行（这就是漂移警报）。
EXPECTED = {
    "pyside6": frozenset(
        {
            "asset",
            "codec",
            "window.multi",
            "window.control",
            "window.screens",
            "window.frameless",
            "window.drag",
            "window.menu",
            "scheme.range",
            "renderCrash",
        }
    ),
    "pywebview": frozenset(
        {
            "asset",
            "codec",
            "window.control",
            "window.multi",
            "window.screens",
            "window.frameless",
        }
    ),
}


def _fake_window() -> object:
    class W:
        def minimize(self) -> None: ...
        def maximize(self) -> None: ...
        def restore(self) -> None: ...
        def toggle_fullscreen(self) -> None: ...
        def destroy(self) -> None: ...

    return W()


def caps_are_in_vocabulary() -> None:
    assert set(PYSIDE6_CAPS) <= VOCAB, f"pyside6 里出现词表外能力: {set(PYSIDE6_CAPS) - VOCAB}"
    assert set(_PYWEBVIEW_CAPS) <= VOCAB, (
        f"pywebview 里出现词表外能力: {set(_PYWEBVIEW_CAPS) - VOCAB}"
    )


def caps_exactly_match_documented_matrix() -> None:
    assert set(PYSIDE6_CAPS) == set(EXPECTED["pyside6"]), (
        f"pyside6 caps 漂移: +{set(PYSIDE6_CAPS) - EXPECTED['pyside6']} -{EXPECTED['pyside6'] - set(PYSIDE6_CAPS)}"
    )
    assert set(_PYWEBVIEW_CAPS) == set(EXPECTED["pywebview"]), (
        f"pywebview caps 漂移: +{set(_PYWEBVIEW_CAPS) - EXPECTED['pywebview']} "
        f"-{EXPECTED['pywebview'] - set(_PYWEBVIEW_CAPS)}"
    )


def pywebview_rejects_declared_unsupported_ops() -> None:
    host = PyWebviewHost()
    # 窗口不存在抛 AxonNotConnectedError（host-protocol 契约，与 eval 一致）
    try:
        host.window_control("nope", "flash")
    except AxonNotConnectedError:
        pass
    else:  # pragma: no cover
        raise AssertionError("未知窗口的 window_control 应抛 AxonNotConnectedError")
    host._windows["w"] = _fake_window()  # noqa: SLF001 - 测的就是宿主内部字典
    try:
        host.window_control("w", "flash")
    except AxonCapabilityError:
        return
    raise AssertionError("pywebview 对 caps 外的 flash 没有抛 AxonCapabilityError")


def qt_registers_itself_and_declares_range() -> None:
    from axon.hosts.host import get_active_host

    host = Pyside6Host()
    assert host.caps() == PYSIDE6_CAPS
    assert get_active_host() is host, "Pyside6Host 没把自己登记为活跃宿主"
    assert "scheme.range" in host.caps()
    # sync 从来没有实现（WebView 的 IPC 是 Promise），不许再声明回来：
    # 真要做必须先有 BlockingQueuedConnection/Atomics 路径 + 对应断言。
    assert "sync" not in PYSIDE6_CAPS and "sync" not in VOCAB


CHECKS = [
    ("caps/vocabulary", caps_are_in_vocabulary),
    ("caps/matrix_exact", caps_exactly_match_documented_matrix),
    ("caps/pywebview_unsupported_raises", pywebview_rejects_declared_unsupported_ops),
    ("caps/qt_active_and_range", qt_registers_itself_and_declares_range),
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
