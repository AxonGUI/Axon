"""Axon 的异常基类。

两端各有一套，但语义对齐：

- ``AxonTimeoutError`` —— 等不到对端回包（Python 侧同时是内置 ``TimeoutError``）
- ``JSRuntimeError``   —— JS 侧抛出、Python 侧收到
- ``AxonNotConnectedError`` —— 目标窗口不存在 / 通道没连好
"""

from __future__ import annotations


class AxonError(Exception):
    """所有 Axon 异常的基类；``code`` 是稳定的机器可读错误码。"""

    code = "AXON"


class AxonTimeoutError(AxonError, TimeoutError):
    """等不到对端回包。"""

    code = "TIMEOUT"


class AxonNotConnectedError(AxonError):
    """目标窗口不存在（或已经关掉）。"""

    code = "NOT_CONNECTED"


class AxonWindowNotReadyError(AxonNotConnectedError):
    """目标窗口还在，但页面还没有完成 `AxonInit()`（通道没就绪）。

    对未就绪窗口的调用不发出去，立即以这个错误失败（不等超时）。
    """

    code = "WINDOW_NOT_READY"


class AxonChannelLostError(AxonError):
    """通道**中途**断开：页面被卸载、渲染进程崩溃/被杀。

    和 ``AxonNotConnectedError`` 的区别是「有没有连上过」：那个是调用根本发不
    出去（窗口不存在、还没握手），这个是调用已经发出去了、回包永远不会来。
    以前这种调用会一直挂在 ``callFutures`` 里直到 ``timeout`` 到期——没写
    ``timeout`` 的话就是永远。
    """

    code = "CHANNEL_LOST"


class JSRuntimeError(AxonError):
    """JS 侧抛出、被转成 Python 异常。"""

    code = "JS_RUNTIME"


class AxonCapabilityError(AxonError):
    """宿主不支持某个能力（见 caps）；调用方按 caps 降级，不要 catch 后静默。"""


def window_not_ready_message(web_name: str) -> str:
    """未就绪窗口的统一错误文案（Python / pywebview / Tauri 三宿主同文）。"""
    return f"窗口 `{web_name}` 还没有就绪（页面还没有完成 AxonInit）"


def window_not_found_message(web_name: str) -> str:
    """窗口不存在的统一错误文案（三宿主同文）。"""
    return f"web `{web_name}` not found"
