"""进程外控制器：别的语言写一个子进程，前端就能像 Python 控制器一样调用它。

线格式见 ``spec/controller-v1.md``。宿主（本模块）负责：

* 第一次调用时拉起子进程、读 hello、登记方法/属性；
* 把 ``Axon.<id>``（前端命名空间）上的调用/读属性/写属性转成一行 JSON 发给子进程；
* 把子进程的 ``ok:false`` 转成前端可见的 ``AxonRemoteError``；
* 进程退出时让在途请求失败，下一次调用时重新拉起（``auto_restart``）。

前端不需要任何改动，也不需要知道控制器是不是本进程内的。
"""

from __future__ import annotations

import asyncio
import json
import os
from typing import Any, Callable, Mapping, Optional, Sequence

PROTOCOL_VERSION = 1


class RemoteControllerError(RuntimeError):
    """控制器返回的远端异常（``type`` + ``message`` + 可选 ``traceback``）。"""

    def __init__(self, type_name: str, message: str, traceback_text: str = "") -> None:
        super().__init__(f"{type_name}: {message}")
        self.type_name = type_name
        self.message = message
        self.traceback_text = traceback_text


class RemoteController:
    """注册给 ``AxonController.register()`` 的进程外控制器。

    >>> AxonController.register(
    ...     RemoteController("Echo", "node", ["sdk/node/echo.js"]),
    ...     id="Echo",
    ... )
    """

    # 供 ``AxonJSCallHandler._dispatch`` 识别：读写属性要走异步通道，
    # 不能在 Qt 主线程上等一个子进程往返。
    __axon_remote__ = True

    def __init__(
        self,
        name: str,
        command: str,
        args: Sequence[str] = (),
        *,
        cwd: Optional[str] = None,
        env: Optional[Mapping[str, str]] = None,
        timeout: float = 10.0,
        auto_restart: bool = True,
    ) -> None:
        self.name = name
        # 供 AxonController.register 在省略 id 时取用；进程内的名字就是它
        self.__axon_controller_id__ = name
        self._command = command
        self._args = list(args)
        self._cwd = cwd
        self._env = dict(env or {})
        self._timeout = timeout
        self._auto_restart = auto_restart
        self._proc: Optional[asyncio.subprocess.Process] = None
        self._reader: Optional[asyncio.Task[None]] = None
        self._lock: Optional[asyncio.Lock] = None
        self._write_lock: Optional[asyncio.Lock] = None
        self._pending: dict[str, asyncio.Future[Any]] = {}
        self._seq = 0
        self._methods: set[str] = set()
        self._props: set[str] = set()
        self._hello: dict[str, Any] = {}
        self._closed = False

    # ------------------------------------------------------------------ #
    # 进程生命周期
    # ------------------------------------------------------------------ #
    async def _ensure_running(self) -> None:
        if self._closed:
            raise RuntimeError(f"控制器 {self.name} 已关闭")
        loop = asyncio.get_running_loop()
        if self._lock is None:
            self._lock = asyncio.Lock()
            self._write_lock = asyncio.Lock()
        async with self._lock:
            proc = self._proc
            if proc is not None and proc.returncode is None:
                return
            if proc is not None and not self._auto_restart:
                raise RuntimeError(f"控制器 {self.name} 已退出（returncode={proc.returncode}）")
            self._proc = await self._spawn(loop)
            self._reader = loop.create_task(self._read_loop(self._proc))

    async def _spawn(self, loop: asyncio.AbstractEventLoop) -> asyncio.subprocess.Process:
        env = dict(os.environ)
        env.update(self._env)
        env.setdefault("PYTHONUNBUFFERED", "1")
        proc = await asyncio.create_subprocess_exec(
            self._command,
            *self._args,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=None,  # 控制器的日志直接进宿主的 stderr
            cwd=self._cwd,
            env=env,
        )
        assert proc.stdout is not None
        try:
            line = await asyncio.wait_for(proc.stdout.readline(), self._timeout)
        except asyncio.TimeoutError:
            proc.kill()
            raise TimeoutError(
                f"控制器 {self.name} 启动后 {self._timeout}s 内没有发 hello"
            ) from None
        if not line:
            raise RuntimeError(f"控制器 {self.name} 启动即退出，没有发 hello")
        hello = json.loads(line)
        if hello.get("op") != "hello":
            proc.kill()
            raise RuntimeError(f"控制器 {self.name} 的第一行不是 hello: {line[:200]!r}")
        version = hello.get("protocol")
        if version != PROTOCOL_VERSION:
            proc.kill()
            raise RuntimeError(
                f"控制器 {self.name} 的协议版本是 {version!r}，宿主只支持 {PROTOCOL_VERSION}"
            )
        self._hello = hello
        self._methods = set(hello.get("methods") or [])
        self._props = set(hello.get("props") or [])
        return proc

    async def _read_loop(self, proc: asyncio.subprocess.Process) -> None:
        assert proc.stdout is not None
        while True:
            line = await proc.stdout.readline()
            if not line:
                self._fail_pending("控制器进程已退出")
                return
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                # 协议之外的行（比如误写到 stdout 的日志）忽略；日志应走 stderr
                continue
            future = self._pending.pop(str(message.get("id")), None)
            if future is None or future.done():
                continue
            if message.get("ok"):
                future.set_result(message.get("value"))
            else:
                error = message.get("error") or {}
                future.set_exception(
                    RemoteControllerError(
                        str(error.get("type") or "Error"),
                        str(error.get("message") or "remote error"),
                        str(error.get("traceback") or ""),
                    )
                )

    def _fail_pending(self, why: str) -> None:
        for future in list(self._pending.values()):
            if not future.done():
                future.set_exception(RuntimeError(f"{self.name}: {why}"))
        self._pending.clear()

    # ------------------------------------------------------------------ #
    # RPC
    # ------------------------------------------------------------------ #
    async def _request(self, payload: dict[str, Any]) -> Any:
        await self._ensure_running()
        proc = self._proc
        assert proc is not None and proc.stdin is not None
        assert self._write_lock is not None
        self._seq += 1
        request_id = str(self._seq)
        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._pending[request_id] = future
        body = {"id": request_id, **payload}
        line = json.dumps(body, ensure_ascii=False, separators=(",", ":")) + "\n"
        async with self._write_lock:
            proc.stdin.write(line.encode("utf-8"))
            await proc.stdin.drain()
        try:
            return await asyncio.wait_for(future, self._timeout)
        except asyncio.TimeoutError:
            self._pending.pop(request_id, None)
            raise TimeoutError(
                f"控制器 {self.name} 没有在 {self._timeout}s 内响应 {payload.get('name')!r}"
            ) from None

    async def invoke(self, method: str, *args: Any, **kwargs: Any) -> Any:
        """调用远端方法（``call``）。"""
        return await self._request(
            {"op": "call", "name": method, "args": list(args), "kwargs": kwargs}
        )

    async def get_attr_async(self, prop: str) -> Any:
        """读远端属性（``get``）。"""
        return await self._request({"op": "get", "name": prop})

    async def set_prop_async(self, prop: str, value: Any) -> None:
        """写远端属性（``set``）。"""
        await self._request({"op": "set", "name": prop, "value": value})

    # ------------------------------------------------------------------ #
    # 给 AxonJSCallHandler 用的鸭子接口
    # ------------------------------------------------------------------ #
    def __getattr__(self, item: str) -> Callable[..., Any]:
        # 内部属性（_proc / _lock …）必须走真实属性，不能被吞成远程方法；
        # 否则 ``getattr(obj, "__axon_remote__")`` 之类的探测会凭空成功。
        if item.startswith("_"):
            raise AttributeError(item)

        async def method(*args: Any, **kwargs: Any) -> Any:
            return await self.invoke(item, *args, **kwargs)

        method.__name__ = item
        return method

    def close(self) -> None:
        """关掉控制器（测试收尾用）。进程退出后不能再用。"""
        self._closed = True
        proc = self._proc
        if proc is not None and proc.returncode is None:
            proc.kill()
        self._fail_pending("控制器已关闭")
