"""Protocol-agnostic MCP server core: initialize / tools/list / tools/call."""

from __future__ import annotations

import dataclasses
import json
import os
import re
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Literal, Mapping, cast

from axon.tools import (
    ToolArgumentError,
    ToolCallContext,
    ToolError,
    ToolNotFoundError,
    ToolRegistry,
    ToolSpec,
)

from .protocol import (
    LATEST_PROTOCOL_VERSION,
    SUPPORTED_PROTOCOL_VERSIONS,
    ErrorCode,
    JsonId,
    JsonRpcError,
    error_response,
    notification,
    request_id_of,
    result_response,
)

DangerousPolicy = Literal["deny", "confirm", "allow"]
ConfirmCallback = Callable[[ToolSpec, dict[str, Any]], bool]
AuditCallback = Callable[["AuditEvent"], None]

_SECRET_KEY = re.compile(r"(pass(word)?|token|secret|api[_-]?key|authorization)", re.I)


@dataclass(frozen=True)
class AuditEvent:
    """One tools/call audit record; safe to serialize as JSON lines."""

    timestamp: str
    request_id: str | int | None
    client: str
    tool: str
    group: str
    dangerous: bool
    ok: bool
    is_error: bool
    duration_ms: float
    arguments: dict[str, Any]
    error: str | None = None


class JsonlAuditWriter:
    """Append audit events as JSON lines (created with 0600 permissions)."""

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)
        self._lock = threading.Lock()

    @property
    def path(self) -> Path:
        """Where audit lines are written."""
        return self._path

    def __call__(self, event: AuditEvent) -> None:
        line = json.dumps(
            dataclasses.asdict(event), ensure_ascii=False, sort_keys=True
        )
        with self._lock:
            parent = self._path.parent
            if str(parent) not in ("", "."):
                parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(
                self._path,
                os.O_WRONLY | os.O_CREAT | os.O_APPEND,
                0o600,
            )
            try:
                with os.fdopen(fd, "a", encoding="utf-8") as handle:
                    handle.write(line + "\n")
                    handle.flush()
            finally:
                try:
                    os.chmod(self._path, 0o600)
                except OSError:
                    pass


def _sanitize(value: Any, depth: int = 0) -> Any:
    if depth > 3:
        return "…"
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for index, (key, item) in enumerate(value.items()):
            if index >= 20:
                out["…"] = f"{len(value) - 20} more keys"
                break
            key_str = str(key)
            if _SECRET_KEY.search(key_str):
                out[key_str] = "***"
            else:
                out[key_str] = _sanitize(item, depth + 1)
        return out
    if isinstance(value, (list, tuple)):
        return [_sanitize(item, depth + 1) for item in list(value)[:20]]
    if isinstance(value, str):
        return value if len(value) <= 200 else value[:200] + "…"
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return str(value)[:200]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class McpServer:
    """MCP protocol handler over a :class:`ToolRegistry`.

    Transports only need to pass decoded JSON-RPC messages to :meth:`handle` and
    deliver the returned response / notifications.  This class never writes to
    a socket or stdio stream itself.
    """

    def __init__(
        self,
        registry: ToolRegistry,
        *,
        groups: list[str] | None = None,
        tools: list[str] | None = None,
        exclude: list[str] | None = None,
        dangerous_policy: DangerousPolicy = "deny",
        confirm: ConfirmCallback | None = None,
        audit: AuditCallback | None = None,
        server_name: str = "axon-gui-mcp",
        server_version: str = "0.1.0",
        instructions: str | None = None,
    ) -> None:
        if dangerous_policy not in ("deny", "confirm", "allow"):
            raise ValueError(f"invalid dangerous_policy: {dangerous_policy!r}")
        if dangerous_policy == "confirm" and confirm is None:
            raise ValueError("dangerous_policy='confirm' requires confirm callback")
        self._registry = registry
        self._groups = set(groups) if groups is not None else None
        self._tools = set(tools) if tools is not None else None
        self._exclude = set(exclude) if exclude is not None else set()
        self._dangerous_policy = dangerous_policy
        self._confirm = confirm
        self._audit = audit
        self._server_name = server_name
        self._server_version = server_version
        self._instructions = instructions
        self._client = "unknown"
        self._initialized = False
        self._notifier: Callable[[dict[str, Any]], None] | None = None
        self._active_lock = threading.Lock()
        self._active: dict[JsonId, ToolCallContext] = {}
        registry.add_listener(self._on_tools_changed)

    def set_notifier(self, callback: Callable[[dict[str, Any]], None] | None) -> None:
        """Set the callback used for server-initiated notifications."""
        self._notifier = callback

    def _notify(self, message: dict[str, Any]) -> None:
        callback = self._notifier
        if callback is None:
            return
        try:
            callback(message)
        except Exception:
            pass

    def _on_tools_changed(self) -> None:
        if self._initialized:
            self._notify(notification("notifications/tools/list_changed"))

    def cancel_all(self) -> None:
        """Request cancellation of every in-flight tools/call."""
        with self._active_lock:
            contexts = list(self._active.values())
        for context in contexts:
            context.cancel()

    def handle(
        self,
        message: Mapping[str, Any],
        *,
        notify: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any] | None:
        """Handle one decoded JSON-RPC message.

        Returns a response dict for requests, or ``None`` for notifications.
        """
        if message.get("jsonrpc") != "2.0":
            return error_response(
                _id_or_none(message),
                ErrorCode.INVALID_REQUEST,
                "jsonrpc must be '2.0'",
            )
        method = message.get("method")
        if not isinstance(method, str):
            # A response (result/error) from a client is not something we answer.
            if "id" in message and ("result" in message or "error" in message):
                return None
            return error_response(
                _id_or_none(message),
                ErrorCode.INVALID_REQUEST,
                "method must be a string",
            )
        has_id = "id" in message
        try:
            request_id = request_id_of(message) if has_id else None
        except JsonRpcError as exc:
            return exc.to_response(None)
        params = message.get("params")
        if params is None:
            params = {}
        if not isinstance(params, Mapping):
            if not has_id:
                return None
            return error_response(
                request_id,
                ErrorCode.INVALID_PARAMS,
                "params must be an object",
            )
        if method == "notifications/cancelled":
            self._handle_cancelled(params)
            return None
        if not has_id:
            if method == "notifications/initialized":
                return None
            return None

        effective_notify = notify if notify is not None else self._notifier
        try:
            result = self._dispatch(
                method,
                cast(Mapping[str, Any], params),
                request_id,
                effective_notify,
            )
        except JsonRpcError as exc:
            return exc.to_response(request_id)
        except Exception as exc:  # noqa: BLE001 - JSON-RPC must return an error
            return error_response(
                request_id,
                ErrorCode.INTERNAL_ERROR,
                f"{type(exc).__name__}: {exc}",
            )
        return result_response(request_id, result)

    def _dispatch(
        self,
        method: str,
        params: Mapping[str, Any],
        request_id: JsonId,
        notify: Callable[[dict[str, Any]], None] | None,
    ) -> dict[str, Any]:
        if method == "initialize":
            return self._initialize(params)
        if method == "ping":
            return {}
        if not self._initialized:
            raise JsonRpcError(
                ErrorCode.INVALID_REQUEST,
                "Server not initialized: send initialize first",
            )
        if method == "tools/list":
            return {"tools": [self._tool_dict(spec) for spec in self._visible_tools()]}
        if method == "tools/call":
            return self._tools_call(params, request_id, notify)
        raise JsonRpcError(
            ErrorCode.METHOD_NOT_FOUND,
            f"Method not found: {method}",
        )

    def _initialize(self, params: Mapping[str, Any]) -> dict[str, Any]:
        requested = params.get("protocolVersion")
        if isinstance(requested, str) and requested in SUPPORTED_PROTOCOL_VERSIONS:
            protocol_version = requested
        else:
            protocol_version = LATEST_PROTOCOL_VERSION
        client_info = params.get("clientInfo")
        if isinstance(client_info, Mapping):
            name = client_info.get("name")
            version = client_info.get("version")
            parts = [str(part) for part in (name, version) if part]
            self._client = " ".join(parts) if parts else "unknown"
        self._initialized = True
        result: dict[str, Any] = {
            "protocolVersion": protocol_version,
            "capabilities": {"tools": {"listChanged": True}},
            "serverInfo": {
                "name": self._server_name,
                "version": self._server_version,
            },
        }
        if self._instructions:
            result["instructions"] = self._instructions
        return result

    def _visible_tools(self) -> list[ToolSpec]:
        specs = self._registry.list_tools()
        out: list[ToolSpec] = []
        for spec in specs:
            if self._groups is not None and spec.group not in self._groups:
                continue
            if self._tools is not None and spec.id not in self._tools:
                continue
            if spec.id in self._exclude:
                continue
            out.append(spec)
        return out

    def _tool_dict(self, spec: ToolSpec) -> dict[str, Any]:
        data: dict[str, Any] = {
            "name": spec.id,
            "description": spec.description,
            "inputSchema": spec.input_schema,
            "annotations": spec.annotations(),
            "_meta": {
                "axon": {
                    "group": spec.group,
                    "dangerous": spec.dangerous,
                    "target": spec.target,
                }
            },
        }
        if spec.title:
            data["title"] = spec.title
        if spec.output_schema is not None and spec.output_schema.get("type") == "object":
            data["outputSchema"] = spec.output_schema
        return data

    def _tools_call(
        self,
        params: Mapping[str, Any],
        request_id: JsonId,
        notify: Callable[[dict[str, Any]], None] | None,
    ) -> dict[str, Any]:
        name = params.get("name")
        if not isinstance(name, str) or not name:
            raise JsonRpcError(
                ErrorCode.INVALID_PARAMS,
                "tools/call requires a string 'name'",
            )
        raw_arguments = params.get("arguments")
        if raw_arguments is None:
            arguments: dict[str, Any] = {}
        elif isinstance(raw_arguments, Mapping):
            arguments = dict(raw_arguments)
        else:
            raise JsonRpcError(
                ErrorCode.INVALID_PARAMS,
                "tools/call 'arguments' must be an object",
            )
        spec = next((item for item in self._visible_tools() if item.id == name), None)
        if spec is None:
            raise JsonRpcError(
                ErrorCode.INVALID_PARAMS,
                f"Tool not found: {name}",
            )

        if spec.dangerous:
            allowed = self._dangerous_policy == "allow"
            if self._dangerous_policy == "confirm" and self._confirm is not None:
                try:
                    allowed = bool(self._confirm(spec, dict(arguments)))
                except Exception:
                    allowed = False
            if not allowed:
                message = (
                    f"ToolDeniedError: dangerous tool requires confirmation: {spec.id}"
                )
                self._record_audit(
                    request_id,
                    spec,
                    arguments,
                    started=time.perf_counter(),
                    is_error=True,
                    error=message,
                )
                return {
                    "content": [{"type": "text", "text": message}],
                    "isError": True,
                }

        meta = params.get("_meta")
        progress_token: Any = None
        if isinstance(meta, Mapping):
            progress_token = meta.get("progressToken")
        context = ToolCallContext(
            request_id="" if request_id is None else str(request_id),
            client=self._client,
            web_name=None,
        )
        if progress_token is not None and notify is not None:

            def report_progress(
                progress: float | None,
                message: str | None,
                data: dict[str, Any] | None,
            ) -> None:
                payload: dict[str, Any] = {
                    "progressToken": progress_token,
                    "progress": progress if progress is not None else 0.0,
                }
                if message is not None:
                    payload["message"] = message
                if data is not None and "total" in data:
                    payload["total"] = data["total"]
                try:
                    notify(notification("notifications/progress", payload))
                except Exception:
                    pass

            context.progress = report_progress

        with self._active_lock:
            self._active[request_id] = context
        started = time.perf_counter()
        try:
            try:
                result = self._registry.invoke(
                    name, arguments, context=context
                )
            except ToolNotFoundError as exc:
                raise JsonRpcError(
                    ErrorCode.INVALID_PARAMS, str(exc)
                ) from exc
            except ToolArgumentError as exc:
                raise JsonRpcError(
                    ErrorCode.INVALID_PARAMS, str(exc)
                ) from exc
            except ToolError as exc:
                raise JsonRpcError(
                    ErrorCode.INTERNAL_ERROR, str(exc)
                ) from exc
        finally:
            with self._active_lock:
                self._active.pop(request_id, None)
        self._record_audit(
            request_id,
            spec,
            arguments,
            started=started,
            is_error=result.is_error,
            error=result.text if result.is_error else None,
        )
        response: dict[str, Any] = {
            "content": [{"type": "text", "text": result.text}],
            "isError": result.is_error,
        }
        if isinstance(result.structured, dict):
            response["structuredContent"] = result.structured
        return response

    def _record_audit(
        self,
        request_id: JsonId,
        spec: ToolSpec,
        arguments: Mapping[str, Any],
        *,
        started: float,
        is_error: bool,
        error: str | None,
    ) -> None:
        if self._audit is None:
            return
        event = AuditEvent(
            timestamp=_now_iso(),
            request_id=request_id,
            client=self._client,
            tool=spec.id,
            group=spec.group,
            dangerous=spec.dangerous,
            ok=not is_error,
            is_error=is_error,
            duration_ms=round((time.perf_counter() - started) * 1000.0, 3),
            arguments=cast(dict[str, Any], _sanitize(dict(arguments))),
            error=error,
        )
        try:
            self._audit(event)
        except Exception:
            pass

    def _handle_cancelled(self, params: Mapping[str, Any]) -> None:
        request_id = params.get("requestId")
        if not isinstance(request_id, (str, int)):
            return
        with self._active_lock:
            context = self._active.get(request_id)
        if context is not None:
            context.cancel()


def _id_or_none(message: Mapping[str, Any]) -> JsonId:
    value = message.get("id")
    if value is None or isinstance(value, (int, str)):
        return value
    return None
