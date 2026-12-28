"""工具投影层的单元测试（纯 Python，零第三方依赖）。

    python -m unittest discover -s hosts/python/tests -p "test_tools.py"
"""

from __future__ import annotations

import asyncio
import dataclasses
import sys
import threading
import time
import unittest
from enum import Enum
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from axon import (  # noqa: E402
    ToolArgumentError,
    ToolCallContext,
    ToolNotFoundError,
    ToolRegistry,
    ToolResult,
    ToolSchemaError,
    ToolSpec,
    tool,
)


class Color(Enum):
    RED = "red"
    BLUE = "blue"


@dataclasses.dataclass
class Point:
    x: int
    y: int = 0


class Files:
    def __init__(self) -> None:
        self.seen: list[str] = []

    @tool(id="files.read_text", group="files", read_only=True, title="读取文本")
    def read_text(self, path: str, limit: int = 10) -> str:
        """读取一个文本文件（测试工具）。"""
        self.seen.append(path)
        return f"{path}:{limit}"

    @tool(group="files", dangerous=True)
    def remove(self, path: str) -> dict[str, Any]:
        return {"removed": path}

    def not_a_tool(self, x: int) -> int:
        return x

    @tool(id="files.async_echo", group="files")
    async def async_echo(self, value: str) -> str:
        await asyncio.sleep(0)
        return f"async:{value}"

    @tool(id="files.slow", group="files", timeout_ms=50)
    def slow(self, seconds: float) -> str:
        time.sleep(seconds)
        return "done"

    @tool(id="files.boom", group="files")
    def boom(self) -> None:
        raise RuntimeError("kaboom")

    @tool(id="files.point", group="files")
    def point(self, p: Point, color: Color = Color.RED) -> Point:
        return Point(p.x + 1, color.value)


class Bad:
    @tool()
    def variadic(self, *args: int) -> None:
        return None

    @tool()
    def weird(self, value: object) -> None:
        return None


class ToolsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.ctl = Files()
        self.reg = ToolRegistry()
        self.specs = self.reg.register(self.ctl, controller_id="Files")

    def tearDown(self) -> None:
        self.reg.close()

    def test_registration_and_spec(self) -> None:
        ids = [s.id for s in self.specs]
        self.assertEqual(
            ids,
            [
                "files.async_echo",
                "files.boom",
                "files.point",
                "files.read_text",
                "files.remove",
                "files.slow",
            ],
        )
        spec = self.reg.get("files.read_text")
        self.assertEqual(spec.title, "读取文本")
        self.assertEqual(spec.description, "读取一个文本文件（测试工具）。")
        self.assertEqual(spec.group, "files")
        self.assertTrue(spec.read_only)
        self.assertFalse(spec.dangerous)
        self.assertEqual(
            spec.input_schema,
            {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "limit": {"type": "integer", "default": 10},
                },
                "required": ["path"],
                "additionalProperties": False,
            },
        )
        self.assertEqual(spec.output_schema, {"type": "string"})
        remove = self.reg.get("files.remove")
        self.assertTrue(remove.dangerous)
        self.assertEqual(remove.annotations()["destructiveHint"], False)
        data = spec.to_dict()
        self.assertEqual(data["id"], "files.read_text")
        self.assertEqual(data["annotations"]["readOnlyHint"], True)

    def test_properties_and_dataclass_literal_schema(self) -> None:
        spec = self.reg.get("files.point")
        schema = spec.input_schema["properties"]
        self.assertEqual(
            schema["p"],
            {
                "type": "object",
                "properties": {
                    "x": {"type": "integer"},
                    "y": {"type": "integer", "default": 0},
                },
                "required": ["x"],
            },
        )
        self.assertEqual(schema["color"], {"enum": ["red", "blue"], "type": "string", "default": "red"})
        self.assertEqual(spec.output_schema["properties"]["x"], {"type": "integer"})

    def test_invoke_and_validation(self) -> None:
        res = self.reg.invoke("files.read_text", {"path": "a.txt"})
        self.assertFalse(res.is_error)
        self.assertEqual(res.text, "a.txt:10")
        self.assertEqual(self.ctl.seen, ["a.txt"])
        res2 = self.reg.invoke("files.remove", {"path": "b"})
        self.assertEqual(res2.text, '{"removed": "b"}')
        self.assertEqual(res2.structured, {"removed": "b"})
        with self.assertRaises(ToolArgumentError):
            self.reg.invoke("files.read_text", {})
        with self.assertRaises(ToolArgumentError):
            self.reg.invoke("files.read_text", {"path": 1})
        with self.assertRaises(ToolArgumentError):
            self.reg.invoke("files.read_text", {"path": "x", "nope": 1})
        with self.assertRaises(ToolNotFoundError):
            self.reg.invoke("files.missing", {})

    def test_async_tool(self) -> None:
        res = self.reg.invoke("files.async_echo", {"value": "x"})
        self.assertFalse(res.is_error)
        self.assertEqual(res.text, "async:x")

    def test_error_and_timeout_are_results(self) -> None:
        err = self.reg.invoke("files.boom", {})
        self.assertTrue(err.is_error)
        self.assertEqual(err.text, "RuntimeError: kaboom")
        t0 = time.monotonic()
        timed = self.reg.invoke("files.slow", {"seconds": 0.3})
        self.assertTrue(timed.is_error)
        self.assertIn("TimeoutError", timed.text)
        self.assertLess(time.monotonic() - t0, 0.25)

    def test_result_truncation(self) -> None:
        reg = ToolRegistry(max_output_chars=5)
        try:
            reg.register(self.ctl, controller_id="Files")
            res = reg.invoke("files.read_text", {"path": "abcdef"})
            self.assertEqual(res.text, "abcde\n...[truncated]")
        finally:
            reg.close()

    def test_listener_and_unregister(self) -> None:
        calls: list[int] = []
        self.reg.add_listener(lambda: calls.append(1))
        self.reg.unregister("files.boom")
        self.assertEqual(calls, [1])
        self.assertEqual([s.id for s in self.reg.list_tools(["files"])][-1], "files.slow")
        self.reg.clear()
        self.assertEqual(calls, [1, 1])
        self.assertEqual(self.reg.list_tools(), [])

    def test_duplicate_and_bad_schema(self) -> None:
        with self.assertRaises(ValueError):
            self.reg.register(self.ctl, controller_id="Files")
        with self.assertRaises(ToolSchemaError):
            ToolRegistry().register(Bad())
        class Dup1:
            @tool(id="same", group="g")
            def a(self) -> None:
                return None
        class Dup2:
            @tool(id="same", group="g")
            def b(self) -> None:
                return None
        reg = ToolRegistry()
        reg.register(Dup1())
        with self.assertRaises(ValueError):
            reg.register(Dup2())
        reg.close()

    def test_cancel_and_progress(self) -> None:
        reports: list[tuple[float | None, str | None]] = []
        ctx = ToolCallContext()
        ctx.progress = lambda p, m, d: reports.append((p, m))
        ctx.report_progress(0.5, "half")
        self.assertEqual(reports, [(0.5, "half")])
        ctx.cancel()
        self.assertTrue(ctx.cancelled())
        res = self.reg.invoke("files.read_text", {"path": "x"}, context=ctx)
        self.assertTrue(res.is_error)
        self.assertEqual(res.text, "Cancelled")


if __name__ == "__main__":
    unittest.main()


class ContextToolTest(unittest.TestCase):
    def test_context_injection_and_progress(self) -> None:
        reports: list[tuple[float | None, str | None]] = []

        class WithCtx:
            @tool(id="ctx.work", group="ctx")
            def work(self, value: str, ctx: ToolCallContext) -> str:
                ctx.report_progress(0.5, "half")
                return value

        reg = ToolRegistry()
        try:
            reg.register(WithCtx())
            spec = reg.get("ctx.work")
            self.assertEqual(list(spec.input_schema["properties"]), ["value"])
            ctx = ToolCallContext()
            ctx.progress = lambda p, m, d: reports.append((p, m))
            res = reg.invoke("ctx.work", {"value": "ok"}, context=ctx)
            self.assertFalse(res.is_error)
            self.assertEqual(res.text, "ok")
            self.assertEqual(reports, [(0.5, "half")])
        finally:
            reg.close()
