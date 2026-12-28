"""Optional MCP adapter for AxonGUI controller tools."""

from __future__ import annotations

from .protocol import LATEST_PROTOCOL_VERSION
from .server import (
    AuditEvent,
    DangerousPolicy,
    JsonlAuditWriter,
    McpServer,
)
from .transports import (
    HttpMcpServer,
    StdioTransport,
    generate_token,
    load_or_create_token,
)

__version__ = "0.1.0"

__all__ = [
    "AuditEvent",
    "DangerousPolicy",
    "HttpMcpServer",
    "JsonlAuditWriter",
    "LATEST_PROTOCOL_VERSION",
    "McpServer",
    "StdioTransport",
    "generate_token",
    "load_or_create_token",
    "__version__",
]
