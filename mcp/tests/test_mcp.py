"""Tests for the optional axon-gui-mcp adapter (stdlib only)."""

from __future__ import annotations

import io
import json
import os
import stat
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "hosts" / "python"))
sys.path.insert(0, str(ROOT / "mcp"))

from axon import ToolCallContext, ToolRegistry, tool  # noqa: E402
from axon_gui_mcp import (  # noqa: E402
    AuditEvent,
    HttpMcpServer,
    JsonlAuditWriter,
    McpServer,
    StdioTransport,
    load_or_create_token,
)


class Calc:
    @tool(id="calc.add", group="calc", read_only=True)
    def add(self, a: int, b: int = 0) -> int:
        """Add two integers."""
        return a + b

    @tool(id="calc.echo", group="calc")
    def echo(self, text: str) -> str:
        return text

    @tool(id="calc.info", group="calc")
    def info(self) -> dict[str, int]:
        return {"a": 1}

    @tool(id="calc.delete", group="danger", dangerous=True)
    def delete(self, name: str) -> str:
        return f"deleted:{name}"

    @tool(id="calc.secret", group="calc")
    def secret(self, password: str, payload: str) -> str:
        return "ok"

    @tool(id="calc.slow", group="calc")
    def slow(self, seconds: float, ctx: ToolCallContext) -> str:
        ctx.report_progress(0.5, "half", {"total": 1})
        time.sleep(seconds)
        return "done"

    @tool(id="calc.admin", group="admin")
    def admin(self) -> str:
        return "admin"


class BadArgs:
    @tool(id="bad.args", group="calc")
    def ping(self, value: int) -> str:
        return str(value)


def _registry() -> ToolRegistry:
    reg = ToolRegistry()
    reg.register(Calc())
    return reg


def _request(method: str, request_id: int | str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    message: dict[str, Any] = {"jsonrpc": "2.0", "id": request_id, "method": method}
    if params is not None:
        message["params"] = params
    return message


class ServerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.reg = _registry()
        self.server = McpServer(self.reg)

    def tearDown(self) -> None:
        self.reg.close()

    def init(self, server: McpServer | None = None) -> dict[str, Any]:
        target = server or self.server
        response = target.handle(
            _request(
                "initialize",
                1,
                {
                    "protocolVersion": "2025-06-18",
                    "clientInfo": {"name": "test-client", "version": "1.0"},
                },
            )
        )
        assert response is not None
        return response

    def test_initialize_and_protocol(self) -> None:
        before = self.server.handle(_request("tools/list", 1))
        assert before is not None
        self.assertIn("error", before)
        self.assertEqual(before["error"]["code"], -32600)
        init = self.init()
        result = init["result"]
        self.assertEqual(result["protocolVersion"], "2025-06-18")
        self.assertEqual(result["serverInfo"]["name"], "axon-gui-mcp")
        self.assertTrue(result["capabilities"]["tools"]["listChanged"])
        self.assertIsNone(
            self.server.handle(
                {"jsonrpc": "2.0", "method": "notifications/initialized"}
            )
        )
        ping = self.server.handle(_request("ping", 2))
        assert ping is not None
        self.assertEqual(ping["result"], {})
        # unknown protocol version falls back to latest
        second = McpServer(self.reg)
        response = second.handle(
            _request("initialize", 3, {"protocolVersion": "1999-01-01"})
        )
        assert response is not None
        self.assertEqual(response["result"]["protocolVersion"], "2025-06-18")
        unknown = self.server.handle(_request("bogus/method", 4))
        assert unknown is not None
        self.assertEqual(unknown["error"]["code"], -32601)

    def test_tools_list_and_filters(self) -> None:
        self.init()
        response = self.server.handle(_request("tools/list", 2))
        assert response is not None
        tools = {item["name"]: item for item in response["result"]["tools"]}
        self.assertEqual(
            sorted(tools),
            [
                "calc.add",
                "calc.admin",
                "calc.delete",
                "calc.echo",
                "calc.info",
                "calc.secret",
                "calc.slow",
            ],
        )
        add = tools["calc.add"]
        self.assertEqual(add["title"], "add")
        self.assertEqual(add["description"], "Add two integers.")
        self.assertEqual(add["annotations"]["readOnlyHint"], True)
        self.assertEqual(add["_meta"]["axon"]["group"], "calc")
        self.assertEqual(add["inputSchema"]["required"], ["a"])
        self.assertNotIn("outputSchema", add)
        self.assertEqual(tools["calc.info"]["outputSchema"]["type"], "object")
        slow = tools["calc.slow"]
        self.assertEqual(list(slow["inputSchema"]["properties"]), ["seconds"])

        reg2 = ToolRegistry()
        reg2.register(Calc())
        try:
            filtered = McpServer(
                reg2,
                groups=["calc"],
                exclude=["calc.secret"],
                tools=None,
            )
            filtered.handle(
                _request("initialize", 1, {"protocolVersion": "2025-06-18"})
            )
            listed = filtered.handle(_request("tools/list", 2))
            assert listed is not None
            names = [item["name"] for item in listed["result"]["tools"]]
            self.assertNotIn("calc.admin", names)
            self.assertNotIn("calc.delete", names)
            self.assertNotIn("calc.secret", names)
            only = McpServer(reg2, tools=["calc.echo"])
            only.handle(
                _request("initialize", 1, {"protocolVersion": "2025-06-18"})
            )
            listed2 = only.handle(_request("tools/list", 2))
            assert listed2 is not None
            self.assertEqual(
                [item["name"] for item in listed2["result"]["tools"]],
                ["calc.echo"],
            )
        finally:
            reg2.close()

    def test_tools_call_and_errors(self) -> None:
        self.init()
        call = self.server.handle(
            _request("tools/call", 2, {"name": "calc.add", "arguments": {"a": 2, "b": 3}})
        )
        assert call is not None
        result = call["result"]
        self.assertEqual(result["content"], [{"type": "text", "text": "5"}])
        self.assertFalse(result["isError"])
        self.assertNotIn("structuredContent", result)
        info = self.server.handle(
            _request("tools/call", 3, {"name": "calc.info", "arguments": {}})
        )
        assert info is not None
        self.assertEqual(info["result"]["structuredContent"], {"a": 1})
        bad = self.server.handle(
            _request("tools/call", 4, {"name": "calc.add", "arguments": {"a": "x"}})
        )
        assert bad is not None
        self.assertEqual(bad["error"]["code"], -32602)
        missing = self.server.handle(
            _request("tools/call", 5, {"name": "calc.nope", "arguments": {}})
        )
        assert missing is not None
        self.assertEqual(missing["error"]["code"], -32602)
        not_object = self.server.handle(
            _request("tools/call", 6, {"name": "calc.add", "arguments": []})
        )
        assert not_object is not None
        self.assertEqual(not_object["error"]["code"], -32602)

    def test_dangerous_policy(self) -> None:
        self.init()
        denied = self.server.handle(
            _request(
                "tools/call",
                2,
                {"name": "calc.delete", "arguments": {"name": "x"}},
            )
        )
        assert denied is not None
        self.assertTrue(denied["result"]["isError"])
        self.assertIn("ToolDeniedError", denied["result"]["content"][0]["text"])

        seen: list[tuple[str, dict[str, Any]]] = []

        def confirm(spec: Any, args: dict[str, Any]) -> bool:
            seen.append((spec.id, args))
            return args.get("name") == "ok"

        confirmed = McpServer(self.reg, dangerous_policy="confirm", confirm=confirm)
        self.init(confirmed)
        no = confirmed.handle(
            _request(
                "tools/call",
                2,
                {"name": "calc.delete", "arguments": {"name": "no"}},
            )
        )
        assert no is not None
        self.assertTrue(no["result"]["isError"])
        yes = confirmed.handle(
            _request(
                "tools/call",
                3,
                {"name": "calc.delete", "arguments": {"name": "ok"}},
            )
        )
        assert yes is not None
        self.assertEqual(yes["result"]["content"][0]["text"], "deleted:ok")
        self.assertEqual([item[0] for item in seen], ["calc.delete", "calc.delete"])

        allowed = McpServer(self.reg, dangerous_policy="allow")
        self.init(allowed)
        ok = allowed.handle(
            _request(
                "tools/call",
                2,
                {"name": "calc.delete", "arguments": {"name": "y"}},
            )
        )
        assert ok is not None
        self.assertEqual(ok["result"]["content"][0]["text"], "deleted:y")
        with self.assertRaises(ValueError):
            McpServer(self.reg, dangerous_policy="confirm")

    def test_progress_and_cancel(self) -> None:
        self.init()
        notes: list[dict[str, Any]] = []
        res = self.server.handle(
            _request(
                "tools/call",
                2,
                {
                    "name": "calc.slow",
                    "arguments": {"seconds": 0.01},
                    "_meta": {"progressToken": "p1"},
                },
            ),
            notify=notes.append,
        )
        assert res is not None
        self.assertEqual(res["result"]["content"][0]["text"], "done")
        progress = [n for n in notes if n.get("method") == "notifications/progress"]
        self.assertEqual(len(progress), 1)
        params = progress[0]["params"]
        self.assertEqual(params["progressToken"], "p1")
        self.assertEqual(params["progress"], 0.5)
        self.assertEqual(params["total"], 1)
        self.assertEqual(params["message"], "half")

        holder: dict[str, Any] = {}

        def run_call() -> None:
            holder["response"] = self.server.handle(
                _request(
                    "tools/call",
                    9,
                    {"name": "calc.slow", "arguments": {"seconds": 0.4}},
                )
            )

        thread = threading.Thread(target=run_call)
        thread.start()
        time.sleep(0.05)
        self.server.handle(
            {
                "jsonrpc": "2.0",
                "method": "notifications/cancelled",
                "params": {"requestId": 9, "reason": "test"},
            }
        )
        thread.join(timeout=2.0)
        assert holder.get("response") is not None
        self.assertTrue(holder["response"]["result"]["isError"])
        self.assertEqual(holder["response"]["result"]["content"][0]["text"], "Cancelled")

    def test_audit_and_list_changed(self) -> None:
        events: list[AuditEvent] = []
        notes: list[dict[str, Any]] = []
        audited = McpServer(self.reg, audit=events.append)
        audited.set_notifier(notes.append)
        self.init(audited)
        secret = "s" * 500
        response = audited.handle(
            _request(
                "tools/call",
                2,
                {"name": "calc.secret", "arguments": {"password": "pw", "payload": secret}},
            )
        )
        assert response is not None
        self.assertEqual(len(events), 1)
        event = events[0]
        self.assertEqual(event.tool, "calc.secret")
        self.assertEqual(event.client, "test-client 1.0")
        self.assertEqual(event.request_id, 2)
        self.assertFalse(event.is_error)
        self.assertEqual(event.arguments["password"], "***")
        self.assertLessEqual(len(event.arguments["payload"]), 201)

        class Extra:
            @tool(id="calc.extra", group="calc")
            def extra(self) -> str:
                return "x"

        self.reg.register(Extra())
        changed = [n for n in notes if n.get("method") == "notifications/tools/list_changed"]
        self.assertEqual(len(changed), 1)

    def test_audit_jsonl_writer(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "audit" / "tools.jsonl"
            writer = JsonlAuditWriter(path)
            event = AuditEvent(
                timestamp="t",
                request_id=1,
                client="c",
                tool="a",
                group="g",
                dangerous=False,
                ok=True,
                is_error=False,
                duration_ms=1.0,
                arguments={"x": 1},
            )
            writer(event)
            writer(event)
            lines = path.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 2)
            self.assertEqual(json.loads(lines[0])["tool"], "a")
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)


class TransportTest(unittest.TestCase):
    def setUp(self) -> None:
        self.reg = _registry()

    def tearDown(self) -> None:
        self.reg.close()

    def test_stdio_transport(self) -> None:
        server = McpServer(self.reg)
        messages = [
            _request("initialize", 1, {"protocolVersion": "2025-06-18"}),
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            _request("tools/list", 2),
            _request("tools/call", 3, {"name": "calc.add", "arguments": {"a": 1, "b": 2}}),
        ]
        stdin = io.StringIO("\n".join(json.dumps(m) for m in messages) + "\n")
        stdout = io.StringIO()
        StdioTransport(server, stdin, stdout).serve_forever()
        replies = [json.loads(line) for line in stdout.getvalue().splitlines()]
        self.assertEqual([r["id"] for r in replies], [1, 2, 3])
        self.assertEqual(replies[2]["result"]["content"][0]["text"], "3")
        # malformed line -> parse error response
        stdin2 = io.StringIO("{not json\n")
        stdout2 = io.StringIO()
        StdioTransport(McpServer(self.reg), stdin2, stdout2).serve_forever()
        err = json.loads(stdout2.getvalue().strip())
        self.assertEqual(err["error"]["code"], -32700)

    def test_token_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "control" / "token"
            token = load_or_create_token(path)
            self.assertGreaterEqual(len(token), 32)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            self.assertEqual(load_or_create_token(path), token)
            path.write_text("", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_or_create_token(path)

    def test_http_transport(self) -> None:
        server = McpServer(self.reg)
        http = HttpMcpServer(server, token="secret-token", port=0)
        http.start()
        try:
            url = http.url

            def post(body: object, token: str | None = "secret-token") -> tuple[int, dict[str, Any] | None]:
                data = json.dumps(body).encode("utf-8")
                request = urllib.request.Request(url, data=data, method="POST")
                request.add_header("Content-Type", "application/json")
                if token is not None:
                    request.add_header("Authorization", f"Bearer {token}")
                try:
                    with urllib.request.urlopen(request, timeout=5) as response:
                        raw = response.read()
                        return response.status, json.loads(raw) if raw else None
                except urllib.error.HTTPError as exc:
                    raw = exc.read()
                    return exc.code, json.loads(raw) if raw else None

            status, unauthorized = post(_request("ping", 1), token=None)
            self.assertEqual(status, 401)
            assert unauthorized is not None
            self.assertEqual(unauthorized["error"]["code"], -32600)
            status, wrong = post(_request("ping", 1), token="nope")
            self.assertEqual(status, 401)
            status, init = post(
                _request("initialize", 1, {"protocolVersion": "2025-06-18"})
            )
            self.assertEqual(status, 200)
            assert init is not None
            self.assertEqual(init["result"]["protocolVersion"], "2025-06-18")
            status, note = post({"jsonrpc": "2.0", "method": "notifications/initialized"})
            self.assertEqual(status, 202)
            self.assertIsNone(note)
            status, call = post(
                _request(
                    "tools/call",
                    2,
                    {"name": "calc.echo", "arguments": {"text": "hi"}},
                )
            )
            self.assertEqual(status, 200)
            assert call is not None
            self.assertEqual(call["result"]["content"][0]["text"], "hi")
            # wrong path and method
            bad_url = urllib.request.Request(url + "/nope", data=b"{}", method="POST")
            try:
                urllib.request.urlopen(bad_url, timeout=5)
                raise AssertionError("expected 404")
            except urllib.error.HTTPError as exc:
                self.assertEqual(exc.code, 404)
            get_req = urllib.request.Request(url, method="GET")
            try:
                urllib.request.urlopen(get_req, timeout=5)
                raise AssertionError("expected 405")
            except urllib.error.HTTPError as exc:
                self.assertEqual(exc.code, 405)
        finally:
            http.shutdown()

    def test_http_rejects_missing_token(self) -> None:
        with self.assertRaises(ValueError):
            HttpMcpServer(McpServer(self.reg), token="")


if __name__ == "__main__":
    unittest.main()
