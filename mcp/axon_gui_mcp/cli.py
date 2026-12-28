"""Command line entry point for ``axon-gui-mcp``."""

from __future__ import annotations

import argparse
import functools
import inspect
import importlib
import os
import sys
from pathlib import Path
from typing import Any, Sequence

from axon.tools import ToolRegistry

from . import __version__
from .server import DangerousPolicy, JsonlAuditWriter, McpServer
from .transports import HttpMcpServer, StdioTransport, load_or_create_token


def _split_csv(values: list[str] | None) -> list[str] | None:
    if values is None:
        return None
    out: list[str] = []
    for value in values:
        out.extend(part.strip() for part in value.split(",") if part.strip())
    return out or None


def _is_factory(obj: Any) -> bool:
    return (
        inspect.isfunction(obj)
        or inspect.ismethod(obj)
        or inspect.isbuiltin(obj)
        or isinstance(obj, functools.partial)
    )


def _build_registry(obj: Any, depth: int = 0) -> ToolRegistry:
    if depth > 3:
        raise TypeError("app factory returned too many nested values")
    if isinstance(obj, ToolRegistry):
        return obj
    if inspect.isclass(obj):
        return _build_registry(obj(), depth + 1)
    if _is_factory(obj):
        return _build_registry(obj(), depth + 1)
    if isinstance(obj, (list, tuple, set)):
        registry = ToolRegistry()
        for item in obj:
            registry.register(item)
        return registry
    registry = ToolRegistry()
    registry.register(obj)
    return registry


def load_app(spec: str) -> ToolRegistry:
    """Load ``module:attribute`` into a :class:`ToolRegistry`."""
    module_name, separator, attribute = spec.partition(":")
    if not separator or not module_name or not attribute:
        raise ValueError("--app must look like 'module:attribute'")
    module = importlib.import_module(module_name)
    obj = getattr(module, attribute)
    return _build_registry(obj)


def _default_token_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME")
    root = Path(base) if base else Path.home() / ".config"
    return root / "axon-gui-mcp" / "token"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="axon-gui-mcp",
        description="Expose @tool-annotated Axon controllers over MCP",
    )
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument(
        "--app",
        required=True,
        help="module:attribute — controller, list of controllers, ToolRegistry, or factory",
    )
    parser.add_argument(
        "--transport",
        choices=("stdio", "http"),
        default="stdio",
        help="transport (default: stdio)",
    )
    parser.add_argument("--host", default="127.0.0.1", help="HTTP bind host")
    parser.add_argument("--port", type=int, default=8765, help="HTTP bind port")
    parser.add_argument("--path", default="/mcp", help="HTTP endpoint path")
    parser.add_argument("--token-file", help="Bearer token file (created 0600 if missing)")
    parser.add_argument("--token", help="Bearer token (avoid: prefer --token-file)")
    parser.add_argument("--groups", action="append", help="comma-separated allowed groups")
    parser.add_argument("--tools", action="append", help="comma-separated allowed tool ids")
    parser.add_argument("--exclude", action="append", help="comma-separated excluded tool ids")
    parser.add_argument(
        "--dangerous-policy",
        choices=("deny", "allow"),
        default="deny",
        help="what to do with dangerous=True tools (default: deny)",
    )
    parser.add_argument("--audit-log", help="append JSONL audit events to this path")
    parser.add_argument(
        "--max-output-chars",
        type=int,
        default=None,
        help="truncate tool output after this many characters",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        registry = load_app(args.app)
    except Exception as exc:
        parser.error(f"cannot load --app {args.app!r}: {type(exc).__name__}: {exc}")
    if args.max_output_chars is not None:
        if args.max_output_chars < 0:
            parser.error("--max-output-chars must be >= 0")
        registry.max_output_chars = args.max_output_chars
    policy: DangerousPolicy = args.dangerous_policy
    audit = JsonlAuditWriter(args.audit_log) if args.audit_log else None
    server = McpServer(
        registry,
        groups=_split_csv(args.groups),
        tools=_split_csv(args.tools),
        exclude=_split_csv(args.exclude),
        dangerous_policy=policy,
        audit=audit,
        server_version=__version__,
    )
    if args.transport == "stdio":
        StdioTransport(server).serve_forever()
        return 0
    token = args.token
    token_path: Path | None = None
    if not token:
        token_path = Path(args.token_file) if args.token_file else _default_token_path()
        token = load_or_create_token(token_path)
    elif args.token_file:
        parser.error("--token and --token-file are mutually exclusive")
    http = HttpMcpServer(
        server,
        host=args.host,
        port=args.port,
        path=args.path,
        token=token,
    )
    print(f"axon-gui-mcp listening on {http.url}", file=sys.stderr)
    if token_path is not None:
        print(f"Bearer token file: {token_path}", file=sys.stderr)
    try:
        http.serve_forever()
    except KeyboardInterrupt:
        http.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
