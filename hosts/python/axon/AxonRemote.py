"""进程外控制器：别的语言写一个子进程，前端就能像 Python 控制器一样调用它。

线格式见 ``spec/controller-v2.md``（v1 仍被接受：老 SDK 的 hello 是字符串名）。

宿主（本模块）负责：

* 第一次调用时拉起子进程、读 hello、按控制器名登记方法/属性；
* 把 ``Axon.<id>``（前端命名空间）上的调用/读属性/写属性转成一行 JSON 发给子进程；
* 把子进程的 ``ok:false`` 转成前端可见的 ``AxonRemoteError``；
* 进程退出时让在途请求失败，下一次调用时重新拉起（``auto_restart``）。

一个进程可以声明多个控制器（hello 的 ``controllers`` 表）。它们共享生死：
进程崩溃时全体掉线，``auto_restart`` 也是按进程算的。

前端不需要任何改动，也不需要知道控制器是不是本进程内的、是不是同一个进程。
"""

from __future__ import annotations

import asyncio
import json
import os
import threading
from typing import Any, Callable, Mapping, Optional, Sequence

PROTOCOL_VERSION = 2
# 宿主接受 1（单控制器 hello）和 2（controllers 表）
_SUPPORTED_PROTOCOLS = (1, 2)

# 所有远端进程共用一个事件循环线程；视图在 controller_loop 上 await 时通过
# asyncio.wrap_future 桥过来（两个循环之间不能直接 await）。
_loop = asyncio.new_event_loop()
_loop_thread = threading.Thread(target=_loop.run_forever, daemon=True)
_loop_thread.start()


class RemoteControllerError(RuntimeError):
    """控制器返回的远端异常（``type`` + ``message`` + 可选 ``traceback``）。"""

    def __init__(self, type_name: str, message: str, traceback_text: str = "") -> None:
        super().__init__(f"{type_name}: {message}")
        self.type_name = type_name
        self.message = message
        self.traceback_text = traceback_text


class _ControllerInfo:
    """hello 里一个控制器的暴露面。"""

    def __init__(self, methods: Sequence[str], props: Sequence[str]) -> None:
        self.methods = set(methods)
        self.props = set(props)


class RemoteProcess:
    """一个控制器子进程：spawn、hello 握手、按 ``controller`` 字段路由请求。"""

    def __init__(
        self,
        command: str,
        args: Sequence[str] = (),
        *,
        cwd: Optional[str] = None,
        env: Optional[Mapping[str, str]] = None,
        timeout: float = 10.0,
        auto_restart: bool = True,
        expected: Optional[set[str]] = None,
    ) -> None:
        self._command = command
        self._args = list(args)
        self._cwd = cwd
        self._env = dict(env or {})
        self._timeout = timeout
        self._auto_restart = auto_restart
        self._expected = expected
        self._proc: Optional[asyncio.subprocess.Process] = None
        self._reader: Optional[asyncio.Task[None]] = None
        self._write_lock: Optional[asyncio.Lock] = None
        self._pending: dict[str, asyncio.Future[Any]] = {}
        self._seq = 0
        self._closed = False
        self._hello: dict[str, Any] = {}
        self.controllers: dict[str, _ControllerInfo] = {}
        # 让错误信息能带上"哪个控制器"
        self.display_name = command

    # ------------------------------------------------------------------ #
    # 启动与握手
    # ------------------------------------------------------------------ #
    async def ensure(self) -> asyncio.subprocess.Process:
        if self._closed:
            raise RuntimeError("控制器已关闭")
        if self._proc is not None and self._proc.returncode is None:
            return self._proc
        if self._proc is not None and not self._auto_restart:
            raise RuntimeError(
                f"控制器 {self.display_name} 已退出（returncode={self._proc.returncode}）"
            )

        env = dict(os.environ)
        env.update(self._env)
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
                f"控制器 {self.display_name} 启动后 {self._timeout}s 内没有发 hello"
            ) from None
        if not line:
            proc.kill()
            raise RuntimeError(f"控制器 {self.display_name} 启动即退出，没有发 hello")
        hello = json.loads(line)
        if hello.get("op") != "hello":
            proc.kill()
            raise RuntimeError(
                f"控制器 {self.display_name} 的第一行不是 hello: {line[:200]!r}"
            )
        version = hello.get("protocol")
        if version not in _SUPPORTED_PROTOCOLS:
            proc.kill()
            raise RuntimeError(
                f"控制器 {self.display_name} 的协议版本是 {version!r}，"
                f"宿主支持 {list(_SUPPORTED_PROTOCOLS)}"
            )
        self._hello = hello
        if version == 1:
            name = str(hello.get("name") or "Controller")
            self.controllers = {
                name: _ControllerInfo(hello.get("methods") or [], hello.get("props") or [])
            }
        else:
            declared = hello.get("controllers") or {}
            if not isinstance(declared, dict) or not declared:
                proc.kill()
                raise RuntimeError(
                    f"控制器 {self.display_name} 的 hello 没有 controllers 表"
                )
            self.controllers = {
                str(name): _ControllerInfo(
                    (info or {}).get("methods") or [], (info or {}).get("props") or []
                )
                for name, info in declared.items()
            }
        if self._expected is not None:
            missing = self._expected - set(self.controllers)
            if missing:
                proc.kill()
                raise RuntimeError(
                    f"控制器 {self.display_name} 没有声明 {sorted(missing)}，"
                    f"只声明了 {sorted(self.controllers)}"
                )
        self._proc = proc
        self._write_lock = asyncio.Lock()
        self._reader = asyncio.create_task(self._read_loop(proc))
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
                future.set_exception(RuntimeError(f"{self.display_name}: {why}"))
        self._pending.clear()

    # ------------------------------------------------------------------ #
    # RPC
    # ------------------------------------------------------------------ #
    async def request(
        self,
        controller: str,
        op: str,
        name: str,
        *,
        args: Sequence[Any] = (),
        kwargs: Optional[Mapping[str, Any]] = None,
        value: Any = None,
    ) -> Any:
        proc = await self.ensure()
        assert proc.stdin is not None
        assert self._write_lock is not None
        self._seq += 1
        request_id = str(self._seq)
        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._pending[request_id] = future
        body: dict[str, Any] = {
            "id": request_id,
            "controller": controller,
            "op": op,
            "name": name,
            "args": list(args),
        }
        if kwargs:
            body["kwargs"] = dict(kwargs)
        if op == "set":
            body["value"] = value
        line = json.dumps(body, ensure_ascii=False, separators=(",", ":")) + "\n"
        async with self._write_lock:
            proc.stdin.write(line.encode("utf-8"))
            await proc.stdin.drain()
        try:
            return await asyncio.wait_for(future, self._timeout)
        except asyncio.TimeoutError:
            self._pending.pop(request_id, None)
            raise TimeoutError(
                f"控制器 {controller} 没有在 {self._timeout}s 内响应 {name!r}"
            ) from None

    def close(self) -> None:
        """关掉进程（测试收尾用）。进程退出后不能再用。"""
        self._closed = True
        proc = self._proc
        if proc is not None and proc.returncode is None:
            proc.kill()
        self._fail_pending("控制器已关闭")


class RemoteView:
    """指向某个进程里一个控制器的薄视图：注册给 ``AxonController.register()``。"""

    __axon_remote__ = True  # AxonJSCallHandler._dispatch 据此走异步通道

    def __init__(self, process: RemoteProcess, name: str) -> None:
        self.name = name
        self.__axon_controller_id__ = name
        self._process = process

    async def _bridge(self, coro: Any) -> Any:
        # 请求跑在模块的 _loop 上，这里可能跑在 AxonJSCallHandler 的 controller_loop
        # 上；两个循环之间只能通过 threadsafe future 桥接。
        fut = asyncio.run_coroutine_threadsafe(coro, _loop)
        return await asyncio.wrap_future(fut)

    async def invoke(self, method: str, *args: Any, **kwargs: Any) -> Any:
        """调用远端方法（``call``）。"""
        return await self._bridge(
            self._process.request(self.name, "call", method, args=args, kwargs=kwargs)
        )

    async def get_attr_async(self, prop: str) -> Any:
        """读远端属性（``get``）。"""
        return await self._bridge(self._process.request(self.name, "get", prop))

    async def set_prop_async(self, prop: str, value: Any) -> None:
        """写远端属性（``set``）。"""
        await self._bridge(self._process.request(self.name, "set", prop, value=value))

    def close(self) -> None:
        self._process.close()

    # 属性访问：``AxonController.get_prop`` 在非 remote 路径才会走这里；
    # 这里保持"不认识的私有名不吞"的约定，方便 _dispatch 探测。
    def __getattr__(self, item: str) -> Callable[..., Any]:
        if item.startswith("_"):
            raise AttributeError(item)

        async def method(*args: Any, **kwargs: Any) -> Any:
            return await self.invoke(item, *args, **kwargs)

        method.__name__ = item
        return method


class RemoteController(RemoteView):
    """单控制器进程的便捷写法（向后兼容）。

    >>> AxonController.register(
    ...     RemoteController("Echo", "node", ["sdk/node/echo.mjs"]),
    ... )
    """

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
        process = RemoteProcess(
            command,
            args,
            cwd=cwd,
            env=env,
            timeout=timeout,
            auto_restart=auto_restart,
            expected={name},
        )
        super().__init__(process, name)


class RemoteControllers:
    """一个进程里挂多个控制器：``start()`` 时握手，按 hello 里的名字建视图。

    >>> group = RemoteControllers("node", ["sdk/node/multi.mjs"])
    ... AxonController.register(group)   # 注册 Echo / Math 两个控制器
    """

    def __init__(
        self,
        command: str,
        args: Sequence[str] = (),
        *,
        cwd: Optional[str] = None,
        env: Optional[Mapping[str, str]] = None,
        timeout: float = 10.0,
        auto_restart: bool = True,
    ) -> None:
        self._process = RemoteProcess(
            command,
            args,
            cwd=cwd,
            env=env,
            timeout=timeout,
            auto_restart=auto_restart,
        )
        self.views: dict[str, RemoteView] = {}

    def start(self, timeout: Optional[float] = None) -> "RemoteControllers":
        """同步启动并握手（``AxonController.register`` 需要在 JS 调用前拿到名字）。"""
        fut = asyncio.run_coroutine_threadsafe(self._process.ensure(), _loop)
        fut.result(timeout if timeout is not None else self._process._timeout + 5)
        self.views = {
            name: RemoteView(self._process, name) for name in self._process.controllers
        }
        return self

    @property
    def __axon_controller_ids__(self) -> dict[str, RemoteView]:
        if not self.views:
            self.start()
        return self.views

    def close(self) -> None:
        self._process.close()
