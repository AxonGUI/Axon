from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Property, QObject, Slot

if TYPE_CHECKING:
    from .AxonGUI import AxonGUI

# 桥接协议版本。线格式（压缩标记怎么长）不变就不用加，变的是「方向表」：
# 初始版 = 1：call/get 的返回值两个方向都过 codec、reject 文案首行摘要。
# 老后端根本没有这个属性 ⇒ 前端读到 0，按「什么都不压」的老规矩走。
PROTOCOL_VERSION = 1


class AxonEnv(QObject):
    """暴露给 JS 的环境对象（通道里叫 AxonEnv）。"""

    def __init__(self, web: AxonGUI) -> None:
        super().__init__()
        self._web = web
        self._web_name = web.web_name

    @Property(str, constant=True)
    def web_name(self) -> str:
        return self._web_name

    @Property(bool, constant=True)
    def supports_codec(self) -> bool:
        """告诉前端：这个后端会解压/会压缩大字符串。"""
        return True

    @Property(bool, constant=True)
    def supports_codec_ret(self) -> bool:
        """告诉前端：这个后端也会解压「JS 方法的返回值」。

        老后端（5.8.3 及以前）只解参数、不解返回值，不能收压缩回包——前端
        靠这个属性缺失来保持「返回值不压」。
        """
        return True

    @Property(list, constant=True)
    def caps(self) -> list[str]:
        """宿主能力表（设计 `design/language-matrix.md` §4）。

        前端同步读这个属性得到能力列表（`Axon.caps`），据此决定能不能调
        `Axon.Window.*`、有没有同步语义、是不是真浏览器内核。
        """
        return sorted(self._web.host_caps)

    @Property(int, constant=True)
    def supports_protocol_version(self) -> int:
        """告诉前端：这个后端认的协议版本（缺失 = 0，只有 5.8.6 起才有）。"""
        return PROTOCOL_VERSION

    @Slot(bool)
    def codec(self, enabled: bool) -> None:
        """前端声明自己也会解压，之后才允许后端发压缩块。"""
        self._web._js_codec = bool(enabled)

    @Slot()
    def ready(self) -> None:
        """JS 侧 AxonInit() 完成后回调，标记「前端已经能收事件了」。

        页面加载完成（loadFinished）早于前端通道就绪是常态: 前端此时还没
        连上 onCallSignal, 直接派发 loadFinished 会丢。所以由前端主动报到,
        后端再把攒着的事件派发出去。
        """
        self._web.mark_js_channel_ready()
