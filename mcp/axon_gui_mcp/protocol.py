"""Minimal MCP / JSON-RPC protocol constants and helpers."""

from __future__ import annotations

from enum import IntEnum
from typing import Any, Literal, Mapping

LATEST_PROTOCOL_VERSION = "2025-06-18"
SUPPORTED_PROTOCOL_VERSIONS: tuple[str, ...] = (
    "2025-06-18",
    "2025-03-26",
    "2024-11-05",
)

JsonId = int | str | None
JsonValue = Any


class ErrorCode(IntEnum):
    """JSON-RPC and MCP error codes used by this server."""

    PARSE_ERROR = -32700
    INVALID_REQUEST = -32600
    METHOD_NOT_FOUND = -32601
    INVALID_PARAMS = -32602
    INTERNAL_ERROR = -32603


class JsonRpcError(Exception):
    """An error that should be rendered as a JSON-RPC error response."""

    def __init__(
        self,
        code: int,
        message: str,
        data: Any = None,
    ) -> None:
        super().__init__(message)
        self.code = int(code)
        self.message = message
        self.data = data

    def to_response(self, request_id: JsonId) -> dict[str, Any]:
        error: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.data is not None:
            error["data"] = self.data
        return {"jsonrpc": "2.0", "id": request_id, "error": error}


def result_response(request_id: JsonId, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def error_response(
    request_id: JsonId,
    code: int,
    message: str,
    data: Any = None,
) -> dict[str, Any]:
    return JsonRpcError(code, message, data).to_response(request_id)


def notification(method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    message: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
    if params is not None:
        message["params"] = params
    return message


def is_request(message: Mapping[str, Any]) -> bool:
    return "id" in message and message.get("method") is not None


def request_id_of(message: Mapping[str, Any]) -> JsonId:
    request_id = message.get("id")
    if request_id is None or isinstance(request_id, (int, str)):
        return request_id
    raise JsonRpcError(
        ErrorCode.INVALID_REQUEST,
        "request id must be a string or integer",
    )


TransportName = Literal["stdio", "http"]
