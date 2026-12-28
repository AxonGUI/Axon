"""MCP adapter for AxonGUI controller tools (extra: ``axon-gui[mcp]``)."""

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

from importlib.metadata import PackageNotFoundError, version as _pkg_version

try:
    __version__ = _pkg_version("axon-gui")
except PackageNotFoundError:  # 源码树里未安装时
    __version__ = "0.0.0"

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
