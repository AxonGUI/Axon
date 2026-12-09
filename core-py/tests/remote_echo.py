"""一致性回显控制器（协议 v1）的参考实现。

它只是一个普通进程：从 stdin 读一行 JSON、往 stdout 写一行 JSON。
Node / Go / C# / Rust 的 SDK 都要能让**同一套**断言通过（见 tests/web/tests.js
里的 ``remote/*`` 一组）。
"""

from __future__ import annotations

import json
import sys
import time


class Echo:
    def __init__(self) -> None:
        self.total = 0

    def add(self, a: int, b: int) -> int:
        return a + b

    def echo(self, s: str) -> str:
        return f"remote:{s}"

    def boom(self) -> None:
        raise ValueError("remote-boom")

    def get_total(self) -> int:
        """方法形式的读法：用来证明 set 真的写到了子进程，而不是本地影子属性。"""
        return self.total

    def slow(self, ms: int) -> str:
        time.sleep(ms / 1000)
        return "done"


def main() -> None:
    echo = Echo()
    print(
        json.dumps(
            {
                "op": "hello",
                "protocol": 1,
                "name": "Echo",
                "methods": ["add", "echo", "boom", "slow", "get_total"],
                "props": ["total"],
            },
            ensure_ascii=False,
        ),
        flush=True,
    )

    for line in sys.stdin:
        if not line.strip():
            continue
        message = json.loads(line)
        request_id = message.get("id")
        op = message["op"]
        name = message["name"]
        try:
            if op == "call":
                value = getattr(echo, name)(
                    *(message.get("args") or []), **(message.get("kwargs") or {})
                )
            elif op == "get":
                value = getattr(echo, name)
            else:
                setattr(echo, name, message.get("value"))
                value = None
            print(
                json.dumps(
                    {"id": request_id, "ok": True, "value": value},
                    ensure_ascii=False,
                ),
                flush=True,
            )
        except Exception as exc:  # noqa: BLE001 —— 控制器边界：所有异常都回包
            print(
                json.dumps(
                    {
                        "id": request_id,
                        "ok": False,
                        "error": {
                            "type": type(exc).__name__,
                            "message": str(exc),
                            "traceback": "",
                        },
                    },
                    ensure_ascii=False,
                ),
                flush=True,
            )


if __name__ == "__main__":
    main()
