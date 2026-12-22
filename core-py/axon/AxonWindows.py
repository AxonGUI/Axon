"""窗口注册表（宿主无关）。

内核 / 跨窗口调用只需要按名字拿到「一个窗口对象」（有 ``get_channel``、
``call_js``、``_js_ready`` 这些最小成员），不需要知道它是 Qt 的
``AxonGUI``、pywebview 的 ``PywebviewWeb`` 还是别的宿主。这里就是那张表：

* Qt 宿主：``AxonGUI.instance_dict`` 直接指向 ``windows_dict``（同一个 dict），
  创建/销毁窗口时照旧写入/摘除；
* pywebview 宿主：开窗时 ``register``、关窗时 ``unregister``；
* ``AxonCross`` / ``AxonEvent`` / ``AxonStore`` / ``AxonPYCall`` 只从本模块取
  窗口，不在模块顶层导入 ``AxonGUI``（从而不把 PySide6 拉进无 Qt 的环境）。
"""

from __future__ import annotations

from typing import Any

from .AxonKernel import WebName


#: 还活着的窗口：窗口名 -> 宿主窗口对象（对象形状由各宿主自行保证最小成员）。
windows_dict: dict[WebName, Any] = {}


def register(web_name: WebName, web: Any) -> None:
    """登记一个窗口；同名覆盖（宿主重新打开同名窗口时）。"""
    windows_dict[web_name] = web


def unregister(web_name: WebName, web: Any = None) -> None:
    """摘除一个窗口。给了 ``web`` 时只在注册的正是它时才摘（避免误删新窗口）。"""
    if web is not None and windows_dict.get(web_name) is not web:
        return
    windows_dict.pop(web_name, None)


def get_web(web_name: WebName) -> Any:
    return windows_dict.get(web_name)


def windows() -> list[WebName]:
    """还活着的窗口名（返回新列表：迭代时允许有窗口创建/销毁）。"""
    return list(windows_dict)
