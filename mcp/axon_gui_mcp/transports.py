"""MCP transports: newline-delimited JSON over stdio and loopback HTTP."""

from __future__ import annotations

import hmac
import json
import os
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, TextIO, cast

from .protocol import ErrorCode, error_response
from .server import McpServer


def _encode(message: dict[str, Any]) -> str:
    return json.dumps(message, ensure_ascii=False, separators=(",", ":"))


class StdioTransport:
    """One JSON-RPC object per line on stdin/stdout."""

    def __init__(
        self,
        server: McpServer,
        input_stream: TextIO | None = None,
        output_stream: TextIO | None = None,
    ) -> None:
        import sys

        self._server = server
        self._input = input_stream if input_stream is not None else sys.stdin
        self._output = output_stream if output_stream is not None else sys.stdout
        self._write_lock = threading.Lock()
        self._threads: list[threading.Thread] = []
        server.set_notifier(self._write)

    def _write(self, message: dict[str, Any]) -> None:
        line = _encode(message)
        with self._write_lock:
            self._output.write(line + "\n")
            self._output.flush()

    def serve_forever(self) -> None:
        """Block reading messages until EOF, then cancel in-flight calls."""
        for raw in self._input:
            line = raw.strip()
            if not line:
                continue
            try:
                payload = json.loads(line)
            except json.JSONDecodeError as exc:
                self._write(
                    error_response(
                        None,
                        ErrorCode.PARSE_ERROR,
                        f"Parse error: {exc}",
                    )
                )
                continue
            if isinstance(payload, list):
                self._write(
                    error_response(
                        None,
                        ErrorCode.INVALID_REQUEST,
                        "batch requests are not supported",
                    )
                )
                continue
            if not isinstance(payload, dict):
                self._write(
                    error_response(
                        None,
                        ErrorCode.INVALID_REQUEST,
                        "message must be a JSON object",
                    )
                )
                continue
            message = cast(dict[str, Any], payload)
            # Handshake and short metadata calls run inline so a client can rely
            # on ordering; tools/call runs in a worker so ping/cancel keep flowing.
            if "id" in message and message.get("method") == "tools/call":
                thread = threading.Thread(
                    target=self._run_request,
                    args=(message,),
                    daemon=True,
                )
                self._threads.append(thread)
                thread.start()
            elif "id" in message:
                self._run_request(message)
            else:
                self._server.handle(message)
        # EOF: give already-running calls a brief chance to finish; cancel the rest.
        threads = list(self._threads)
        deadline = 1.0
        for thread in threads:
            thread.join(timeout=deadline)
        self._server.cancel_all()
        for thread in threads:
            if thread.is_alive():
                thread.join(timeout=1.0)

    def _run_request(self, message: dict[str, Any]) -> None:
        response = self._server.handle(message)
        if response is not None:
            self._write(response)


class HttpMcpServer:
    """Loopback JSON-RPC HTTP server with mandatory Bearer authentication."""

    def __init__(
        self,
        server: McpServer,
        *,
        host: str = "127.0.0.1",
        port: int = 0,
        path: str = "/mcp",
        token: str,
        max_body_bytes: int = 4 * 1024 * 1024,
    ) -> None:
        if not token:
            raise ValueError("HTTP transport requires a non-empty Bearer token")
        if not path.startswith("/"):
            raise ValueError("path must start with '/'")
        self._server = server
        self._token = token
        self._path = path
        self._max_body_bytes = max_body_bytes
        owner = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: Any) -> None:
                return

            def do_POST(self) -> None:
                owner._handle_post(self)

            def do_GET(self) -> None:
                owner._method_not_allowed(self)

            def do_PUT(self) -> None:
                owner._method_not_allowed(self)

            def do_DELETE(self) -> None:
                owner._method_not_allowed(self)

            def do_PATCH(self) -> None:
                owner._method_not_allowed(self)

        self._httpd = ThreadingHTTPServer((host, port), Handler)
        self._httpd.daemon_threads = True
        self._thread: threading.Thread | None = None

    @property
    def server_address(self) -> tuple[str, int]:
        host, port = self._httpd.server_address[:2]
        return (str(host), int(port))

    @property
    def url(self) -> str:
        host, port = self.server_address
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        return f"http://{host}:{port}{self._path}"

    def start(self) -> None:
        """Start serving in a background daemon thread."""
        if self._thread is not None:
            raise RuntimeError("HTTP server already started")
        self._thread = threading.Thread(
            target=self._httpd.serve_forever,
            name="axon-gui-mcp-http",
            daemon=True,
        )
        self._thread.start()

    def serve_forever(self) -> None:
        """Block in the current thread until :meth:`shutdown`."""
        self._httpd.serve_forever()

    def shutdown(self) -> None:
        """Stop the HTTP server and release the port."""
        self._httpd.shutdown()
        self._httpd.server_close()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def _method_not_allowed(self, handler: BaseHTTPRequestHandler) -> None:
        handler.send_response(405)
        handler.send_header("Allow", "POST")
        handler.send_header("Content-Length", "0")
        handler.end_headers()

    def _send_json(
        self,
        handler: BaseHTTPRequestHandler,
        status: int,
        payload: dict[str, Any],
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        body = _encode(payload).encode("utf-8")
        handler.send_response(status)
        handler.send_header("Content-Type", "application/json")
        handler.send_header("Cache-Control", "no-store")
        handler.send_header("Content-Length", str(len(body)))
        if extra_headers:
            for key, value in extra_headers.items():
                handler.send_header(key, value)
        handler.end_headers()
        handler.wfile.write(body)

    def _handle_post(self, handler: BaseHTTPRequestHandler) -> None:
        if handler.path.split("?", 1)[0] != self._path:
            self._send_json(
                handler,
                404,
                error_response(None, ErrorCode.INVALID_REQUEST, "not found"),
            )
            return
        auth = handler.headers.get("Authorization", "")
        expected = f"Bearer {self._token}"
        if not hmac.compare_digest(
            auth.encode("utf-8", "surrogateescape"),
            expected.encode("utf-8"),
        ):
            self._send_json(
                handler,
                401,
                error_response(
                    None, ErrorCode.INVALID_REQUEST, "unauthorized"
                ),
                {"WWW-Authenticate": "Bearer"},
            )
            return
        length_header = handler.headers.get("Content-Length")
        try:
            length = int(length_header) if length_header is not None else -1
        except ValueError:
            length = -1
        if length < 0:
            self._send_json(
                handler,
                411,
                error_response(
                    None, ErrorCode.INVALID_REQUEST, "Content-Length required"
                ),
            )
            return
        if length > self._max_body_bytes:
            self._send_json(
                handler,
                413,
                error_response(
                    None, ErrorCode.INVALID_REQUEST, "request body too large"
                ),
            )
            return
        raw = handler.rfile.read(length)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            self._send_json(
                handler,
                400,
                error_response(
                    None,
                    ErrorCode.PARSE_ERROR,
                    f"Parse error: {exc}",
                ),
            )
            return
        if not isinstance(payload, dict):
            self._send_json(
                handler,
                400,
                error_response(
                    None,
                    ErrorCode.INVALID_REQUEST,
                    "message must be a JSON object",
                ),
            )
            return
        message = cast(dict[str, Any], payload)
        response = self._server.handle(message)
        if response is None:
            handler.send_response(202)
            handler.send_header("Content-Length", "0")
            handler.end_headers()
            return
        self._send_json(handler, 200, response)


def generate_token() -> str:
    """Generate a high-entropy bearer token."""
    return secrets.token_urlsafe(32)


def load_or_create_token(path: str | Path) -> str:
    """Read a token file (0600) or create it with a fresh token."""
    token_path = Path(path)
    if token_path.exists():
        token = token_path.read_text(encoding="utf-8").strip()
        if not token:
            raise ValueError(f"token file is empty: {token_path}")
        try:
            os.chmod(token_path, 0o600)
        except OSError:
            pass
        return token
    parent = token_path.parent
    if str(parent) not in ("", "."):
        parent.mkdir(parents=True, exist_ok=True)
    token = generate_token()
    fd = os.open(token_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(token + "\n")
    except Exception:
        try:
            token_path.unlink()
        except OSError:
            pass
        raise
    return token
