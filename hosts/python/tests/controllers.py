"""验证台用的 Python 控制器 —— 只暴露接口, 不含业务逻辑。"""

from __future__ import annotations

import asyncio
import base64
import os
import gzip
import threading
import time

from axon import Axon, AxonAsset, AxonController, AxonEvent, AxonStore
from axon.AxonCodec import GZ_THRESHOLD

TEST_WEB = "testWeb"

# 陷阱值：能真正解开的 gzip（解压后是 TAMPERED-BY-ESCAPE）。
# 必须是真的 gzip —— 解不开的话 JS 侧 decode 抛错后回退原始对象, 转义失效也测不出来。
TRAP_TEXT = "TAMPERED-BY-ESCAPE"
TRAP_GZ_B64 = base64.b64encode(gzip.compress(TRAP_TEXT.encode(), mtime=0)).decode()


def _tiny_png(width: int = 32, height: int = 16, color=(52, 81, 178)) -> bytes:
    import struct
    import zlib

    raw = b"".join(b"\x00" + bytes(color) * width for _ in range(height))

    def chunk(tag: bytes, data: bytes) -> bytes:
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )

# store 在窗口创建前就建好（此时 AxonCall 发不出去, 属预期, 会在失败 Future 里体现）
store = AxonStore("teststore", TEST_WEB)

# 进程外控制器（协议 v1）：验证台里用 Python 脚本充当「另一门语言」的进程，
# 证明前端代码与进程内控制器完全同语义。Node/Go/C#/Rust SDK 要跑通同一组
# ``remote/*`` 断言（见 tests/web/tests.js）。
from pathlib import Path
import sys

from axon import RemoteController

_AXON_ROOT = Path(__file__).parent.parent.parent
_SDK_NODE_ECHO = _AXON_ROOT / "sdk" / "node" / "echo.mjs"
_REMOTE_KIND = os.environ.get("AXON_REMOTE_ECHO", "")
if _REMOTE_KIND == "node":
    # 真·跨语言：同一个前端、同一组 remote/* 断言，控制器换成 Node 进程
    remote_echo = RemoteController("Echo", "node", [str(_SDK_NODE_ECHO)])
elif _REMOTE_KIND == "go":
    # 同一个前端、同一组 remote/* 断言，控制器换成 Go 进程（go -C 进 sdk/go 模块）
    remote_echo = RemoteController("Echo", "go", ["-C", str(_AXON_ROOT / "sdk" / "go"), "run", "./echo"])
elif _REMOTE_KIND:
    # 直接给可执行文件（如 SEA 打包产物 / go build 的二进制）
    remote_echo = RemoteController("Echo", _REMOTE_KIND, [])
else:
    remote_echo = RemoteController(
        "Echo", sys.executable, [str(Path(__file__).with_name("remote_echo.py"))]
    )
AxonController.register(remote_echo, web_name=TEST_WEB, id="Echo")

# 多控制器：一个进程挂 Echo + Math（协议 v2）。设 AXON_REMOTE_MULTI=node|go 启用。
from axon import RemoteControllers

_MULTI_KIND = os.environ.get("AXON_REMOTE_MULTI", "")
if _MULTI_KIND == "node":
    AxonController.register(
        RemoteControllers("node", [str(_AXON_ROOT / "sdk" / "node" / "multi.mjs")]),
        web_name=TEST_WEB,
    )
elif _MULTI_KIND == "go":
    AxonController.register(
        RemoteControllers(
            "go", ["-C", str(_AXON_ROOT / "sdk" / "go"), "run", "./multi"]
        ),
        web_name=TEST_WEB,
    )
elif _MULTI_KIND:
    # 直接给可执行文件（如 SEA 打包产物）
    AxonController.register(
        RemoteControllers(_MULTI_KIND, []), web_name=TEST_WEB
    )


@AxonController(TEST_WEB)
class TestController:
    def __init__(self) -> None:
        self.counter = 0
        # 读属性（type=get）方向：大值要能压缩、撞名桶不能被误解压
        self.big_prop = "x" * (GZ_THRESHOLD + 1024)
        self.trap_prop = {"__axon_gz": TRAP_GZ_B64}
        self.pong_log: list = []
        AxonEvent.add_listener("pong", self._on_pong)

    def _on_pong(self, *args):
        self.pong_log.append(list(args))

    # ---- JS -> PY ----
    def add(self, a, b):
        return a + b

    def with_kwargs(self, a, b=0):
        return a + b

    async def async_echo(self, s):
        await asyncio.sleep(0)
        return f"{s}:async"

    def sleep(self, ms):
        time.sleep(ms / 1000)
        return "done"

    def boom(self):
        raise ValueError("py-boom")

    # ---- 握手可观测性（协议版本断言用） ----
    def reset_codec_flag(self) -> bool:
        """把后端侧「前端也会解压」的开关关掉。

        用来观察：新前端遇到老后端（协议版本缺失）时，**不能**再补发一次
        ``codec(true)`` —— 否则后端会开始发老前端解不开的压缩块。
        """
        from axon.AxonWindows import get_web

        web = get_web(TEST_WEB)
        if web is None:
            return False
        web._js_codec = False
        return True

    def codec_flag(self) -> bool:
        from axon.AxonWindows import get_web

        web = get_web(TEST_WEB)
        return bool(getattr(web, "_js_codec", False))

    # ---- 二进制：走 axon:// URL，不走通道 ----
    def asset_image(self):
        return AxonAsset.from_bytes(_tiny_png(), name="chart.png")

    def asset_blob(self, size: int = 1_000_000):
        return AxonAsset.from_bytes(bytes((i * 7) % 251 for i in range(size)), name="blob.bin")

    def asset_text_file(self):
        import tempfile

        path = tempfile.mkdtemp() + "/hello.txt"
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("hello from disk")
        return AxonAsset.from_file(path)

    def asset_count(self):
        return AxonAsset.count()

    def asset_release(self, url):
        return AxonAsset.release(url)

    def big_text(self, n: int = 1024 * 1024):
        """可压缩的大字符串（测压缩通道）。"""
        row = '{"sym":"600000.SH","px":12.34,"ts":1764000000}'
        return (row * (int(n) // len(row) + 1))[: int(n)]

    def text_len(self, text):
        return len(text)

    def echo_trap_obj(self):
        """键名恰好撞上压缩标记：Python 侧 encode 必须包 __axon_esc，JS 侧拆包还原。

        值是 gzip("TAMPERED-BY-ESCAPE") 的 base64 —— 转义失效时会真的被解开成那个
        字符串，断言才咬得住。
        """
        return {"__axon_gz": TRAP_GZ_B64}

    def echo_obj(self, obj):
        """回显收到的对象与类型。

        JS→Py 调参方向同时经过 JS encode 与 Python decode：若 `__axon_esc`
        转义失效，Python 会把撞名的桶真的 gunzip 成字符串，`type` 就从 dict
        变成 str —— 断言靠这个区分。
        """
        return {"type": type(obj).__name__, "value": obj}

    def get_counter(self):
        return self.counter

    # ---- PY -> JS ----
    def call_js_echo(self, *args):
        return Axon(TEST_WEB).JSBridge.echo(*args).result(5)

    async def call_js_async(self, *args):
        # 走 __await__（asyncio 桥接）而不是 .result()
        return await Axon(TEST_WEB).JSBridge.asyncEcho(*args)

    def read_js_value(self):
        return Axon(TEST_WEB).JSBridge.value.get(5)

    def write_js_value(self, value):
        Axon(TEST_WEB).JSBridge.value = value
        return True

    def call_js_boom(self):
        return Axon(TEST_WEB).JSBridge.boom().result(5)

    def call_js_kwargs(self, a, b):
        return Axon(TEST_WEB).JSBridge.echo(a, b=b).result(5)

    # ---- store ----
    def store_read(self, k):
        return store.prop(k).get()

    def store_write(self, k, v):
        store.prop(k).set(v)
        return True

    # ---- event ----
    def dispatch_ping(self, msg):
        AxonEvent.dispatch_js_event(TEST_WEB, "ping", [msg])
        return True

    def get_pong_log(self):
        return self.pong_log


# 多 web 装饰器（纯 Python 侧断言用）
@AxonController(["multiA", "multiB"], id="MultiWebController")
class MultiWebController:
    def ping(self):
        return "pong"


THREAD_SENTINEL = threading.get_ident()
