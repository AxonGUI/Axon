"""``AxonMagicGUI`` 已迁到 ``axon.hosts.qt_magicgui``（Qt 宿主能力）。

它靠 Qt 主线程的 ``runSignal`` 把 Python 可调用对象投递过去，没有 Qt 事件循环
就无法工作，因此归在 Qt 宿主里；这里只保留旧的导入路径。
"""

from .hosts.qt_magicgui import AxonMagicGUI

__all__ = ["AxonMagicGUI"]
