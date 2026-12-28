"""控制器 → 工具的通用投影层（宿主无关、协议无关、零第三方依赖）。

这一层只回答两个问题：**有哪些工具可以暴露**、**怎么调用它们**。MCP、CLI、
Agent 或其他协议适配器都应当只消费这里的 ``ToolRegistry``，不要把协议细节塞进
``axon`` 核心。

控制器方法默认不暴露；只有显式标注 ``@tool(...)`` 的方法才会进入注册表：

    class Files:
        @tool(id="files.read_text", group="files", read_only=True)
        def read_text(self, path: str) -> str:
            ...

    registry = ToolRegistry()
    registry.register(Files())

参数 schema 从类型注解和默认值推导；无法稳定推导的签名（``*args`` /
``**kwargs`` / 未知类型）在注册时直接拒绝，避免生成一个模型看不懂的 schema。
"""

from __future__ import annotations

import asyncio
import dataclasses
import datetime
import decimal
import enum
import inspect
import json
import os
import re
import threading
import types
import typing
import uuid
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
from dataclasses import dataclass, field
from pathlib import Path
from typing import (
    Any,
    Callable,
    Iterable,
    Literal,
    Mapping,
    TypeVar,
    cast,
    get_args,
    get_origin,
    get_type_hints,
)

Target = Literal["none", "main", "any"]

MAX_SCHEMA_DEPTH = 4
DEFAULT_MAX_OUTPUT_CHARS = 200_000
_TOOL_ATTR = "__axon_tool_meta__"


class ToolError(Exception):
    """工具层的基类异常。"""


class ToolNotFoundError(ToolError):
    """注册表里没有这个工具。"""


class ToolArgumentError(ToolError):
    """调用参数不符合工具 schema。"""


class ToolSchemaError(ToolError):
    """控制器签名无法稳定地转换成工具 schema。"""


@dataclass(frozen=True)
class ToolSpec:
    """一个可暴露工具的描述；与 MCP 等协议解耦。"""

    id: str
    title: str
    description: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any] | None = None
    group: str = ""
    dangerous: bool = False
    read_only: bool = False
    destructive: bool = False
    idempotent: bool = False
    open_world: bool = False
    target: Target = "none"
    timeout_ms: int | None = None

    def annotations(self) -> dict[str, bool]:
        """MCP 风格的能力提示（bool 值，语义由调用方决定是否采用）。"""
        return {
            "readOnlyHint": self.read_only,
            "destructiveHint": self.destructive,
            "idempotentHint": self.idempotent,
            "openWorldHint": self.open_world,
        }

    def to_dict(self) -> dict[str, Any]:
        """JSON 友好的完整描述（manifest / 调试 / 适配器共用）。"""
        data: dict[str, Any] = {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "inputSchema": self.input_schema,
            "group": self.group,
            "dangerous": self.dangerous,
            "annotations": self.annotations(),
            "target": self.target,
        }
        if self.output_schema is not None:
            data["outputSchema"] = self.output_schema
        if self.timeout_ms is not None:
            data["timeoutMs"] = self.timeout_ms
        return data


@dataclass
class ToolCallContext:
    """一次工具调用的上下文；由适配器构造并传入。"""

    request_id: str = ""
    client: str = ""
    web_name: str | None = None
    cancel_event: threading.Event = field(default_factory=threading.Event)
    progress: (
        Callable[[float | None, str | None, dict[str, Any] | None], None] | None
    ) = None

    def cancelled(self) -> bool:
        """调用方是否请求取消。"""
        return self.cancel_event.is_set()

    def cancel(self) -> None:
        """请求取消当前调用（协作式；同步方法不会被打断）。"""
        self.cancel_event.set()

    def report_progress(
        self,
        progress: float | None = None,
        message: str | None = None,
        data: dict[str, Any] | None = None,
    ) -> None:
        """向支持进度的适配器报告进度。"""
        if self.progress is not None:
            self.progress(progress, message, data)


@dataclass
class ToolResult:
    """工具调用的结果。"""

    text: str
    structured: Any = None
    is_error: bool = False

    @classmethod
    def error(cls, message: str) -> ToolResult:
        """构造一个失败结果。"""
        return cls(text=message, is_error=True)


@dataclass(frozen=True)
class _ToolMeta:
    id: str | None
    title: str | None
    description: str | None
    group: str | None
    dangerous: bool
    read_only: bool
    destructive: bool
    idempotent: bool
    open_world: bool
    target: Target
    timeout_ms: int | None
    input_schema: dict[str, Any] | None
    output_schema: dict[str, Any] | None


F = TypeVar("F", bound=Callable[..., Any])


def tool(
    *,
    id: str | None = None,
    title: str | None = None,
    description: str | None = None,
    group: str | None = None,
    dangerous: bool = False,
    read_only: bool = False,
    destructive: bool = False,
    idempotent: bool = False,
    open_world: bool = False,
    target: Target = "none",
    timeout_ms: int | None = None,
    input_schema: dict[str, Any] | None = None,
    output_schema: dict[str, Any] | None = None,
) -> Callable[[F], F]:
    """把控制器方法显式标注为可暴露工具。

    ``id`` 不填时由 ``<控制器命名空间>.<方法名>`` 推导；``group`` 不填时用控制器
    命名空间。``dangerous=True`` 的工具由适配器决定是否需要人工确认。
    """
    if target not in ("none", "main", "any"):
        raise ValueError(f"invalid tool target: {target!r}")

    def decorator(func: F) -> F:
        meta = _ToolMeta(
            id=id,
            title=title,
            description=description,
            group=group,
            dangerous=dangerous,
            read_only=read_only,
            destructive=destructive,
            idempotent=idempotent,
            open_world=open_world,
            target=target,
            timeout_ms=timeout_ms,
            input_schema=input_schema,
            output_schema=output_schema,
        )
        setattr(func, _TOOL_ATTR, meta)
        return func

    return decorator


def _tool_meta(func: Any) -> _ToolMeta | None:
    meta = getattr(func, _TOOL_ATTR, None)
    return meta if isinstance(meta, _ToolMeta) else None


def _snake_case(name: str) -> str:
    name = re.sub(r"(?<=[a-z0-9])([A-Z])", r"_\1", name)
    name = re.sub(r"(?<=[A-Z])([A-Z][a-z])", r"_\1", name)
    return name.replace("-", "_").lower()


def _jsonable_default(value: Any) -> Any:
    if isinstance(value, enum.Enum):
        return value.value
    try:
        json.dumps(value, ensure_ascii=False)
    except (TypeError, ValueError):
        return str(value)
    return value


def _schema_from_annotation(
    annotation: Any,
    *,
    seen: frozenset[type[Any]] = frozenset(),
    depth: int = 0,
) -> dict[str, Any]:
    """把 Python 类型注解转成 JSON Schema 子集。"""
    if annotation is inspect.Parameter.empty or annotation is Any:
        return {}
    if annotation is None or annotation is type(None):
        return {"type": "null"}
    if annotation is typing.Any:
        return {}
    if isinstance(annotation, TypeVar):
        return {}

    origin = get_origin(annotation)
    args = get_args(annotation)

    if origin is typing.Annotated:
        if not args:
            return {}
        return _schema_from_annotation(args[0], seen=seen, depth=depth)

    if origin in (typing.Union, types.UnionType):
        parts = [
            _schema_from_annotation(arg, seen=seen, depth=depth)
            for arg in args
            if arg is not type(None)
        ]
        nullable = any(arg is type(None) for arg in args)
        if nullable:
            parts.append({"type": "null"})
        if not parts:
            return {}
        if len(parts) == 1:
            return parts[0]
        return {"anyOf": parts}

    if origin is typing.Literal:
        values = list(args)
        if not values:
            return {}
        schema: dict[str, Any] = {"enum": values}
        value_types = {
            "string" if isinstance(v, str) else
            "boolean" if isinstance(v, bool) else
            "integer" if isinstance(v, int) else
            "number" if isinstance(v, float) else
            "null" if v is None else None
            for v in values
        }
        if len(value_types) == 1 and None not in value_types:
            schema["type"] = next(iter(value_types))
        return schema

    if origin in (list, typing.List):
        schema = {"type": "array"}
        if args:
            schema["items"] = _schema_from_annotation(
                args[0], seen=seen, depth=depth
            )
        return schema
    if origin in (set, frozenset, typing.Set, typing.FrozenSet):
        schema = {"type": "array", "uniqueItems": True}
        if args:
            schema["items"] = _schema_from_annotation(
                args[0], seen=seen, depth=depth
            )
        return schema
    if origin in (tuple, typing.Tuple):
        schema = {"type": "array"}
        if len(args) == 2 and args[1] is Ellipsis:
            schema["items"] = _schema_from_annotation(
                args[0], seen=seen, depth=depth
            )
        return schema
    if origin in (dict, typing.Dict):
        schema = {"type": "object"}
        if len(args) == 2:
            key_schema = _schema_from_annotation(args[0], seen=seen, depth=depth)
            if key_schema.get("type") not in (None, "string"):
                raise ToolSchemaError(
                    f"dict key type must be str, got {args[0]!r}"
                )
            if args[1] is not Any:
                schema["additionalProperties"] = _schema_from_annotation(
                    args[1], seen=seen, depth=depth
                )
        return schema

    if annotation is list:
        return {"type": "array"}
    if annotation is dict:
        return {"type": "object"}
    if annotation is tuple:
        return {"type": "array"}
    if annotation in (set, frozenset):
        return {"type": "array", "uniqueItems": True}

    if isinstance(annotation, type) and issubclass(annotation, enum.Enum):
        values = []
        for member in annotation:
            values.append(member.value if _is_json_scalar(member.value) else member.name)
        schema = {"enum": values}
        if values and all(isinstance(v, str) for v in values):
            schema["type"] = "string"
        return schema

    if isinstance(annotation, type) and dataclasses.is_dataclass(annotation):
        if annotation in seen or depth >= MAX_SCHEMA_DEPTH:
            return {"type": "object"}
        props: dict[str, Any] = {}
        required: list[str] = []
        for item in dataclasses.fields(annotation):
            try:
                field_type = item.type
                # dataclass field.type 可能是字符串（from __future__ import annotations）
                if isinstance(field_type, str):
                    field_type = get_type_hints(annotation).get(item.name, Any)
                props[item.name] = _schema_from_annotation(
                    field_type, seen=seen | {annotation}, depth=depth + 1
                )
            except ToolSchemaError:
                raise
            except Exception as exc:
                raise ToolSchemaError(
                    f"cannot resolve dataclass field {annotation.__name__}.{item.name}: {exc}"
                ) from exc
            if (
                item.default is dataclasses.MISSING
                and item.default_factory is dataclasses.MISSING
            ):
                required.append(item.name)
            elif item.default is not dataclasses.MISSING:
                props[item.name]["default"] = _jsonable_default(item.default)
        schema = {"type": "object", "properties": props}
        if required:
            schema["required"] = required
        return schema

    scalar = _SCALAR_SCHEMAS.get(annotation)
    if scalar is not None:
        return dict(scalar)

    # 字符串形式的注解（有时 get_type_hints 没展开干净）
    if isinstance(annotation, str):
        raise ToolSchemaError(f"unresolved forward reference: {annotation!r}")

    raise ToolSchemaError(f"unsupported parameter/output type: {annotation!r}")


_SCALAR_SCHEMAS: dict[Any, dict[str, Any]] = {
    bool: {"type": "boolean"},
    int: {"type": "integer"},
    float: {"type": "number"},
    str: {"type": "string"},
    bytes: {"type": "string"},
    datetime.datetime: {"type": "string", "format": "date-time"},
    datetime.date: {"type": "string", "format": "date"},
    datetime.time: {"type": "string", "format": "time"},
    uuid.UUID: {"type": "string", "format": "uuid"},
    Path: {"type": "string"},
    decimal.Decimal: {"type": "string"},
}


def _is_json_scalar(value: Any) -> bool:
    return value is None or isinstance(value, (str, int, float, bool))


def _input_schema_from_signature(
    func: Callable[..., Any], meta: _ToolMeta
) -> dict[str, Any]:
    if meta.input_schema is not None:
        return meta.input_schema
    try:
        hints = get_type_hints(func, include_extras=True)
    except Exception as exc:
        raise ToolSchemaError(f"cannot resolve type hints: {exc}") from exc
    try:
        signature = inspect.signature(func)
    except (TypeError, ValueError) as exc:
        raise ToolSchemaError(f"cannot inspect signature: {exc}") from exc

    properties: dict[str, Any] = {}
    required: list[str] = []
    for name, param in signature.parameters.items():
        if name in ("self", "cls"):
            continue
        if param.kind in (
            inspect.Parameter.VAR_POSITIONAL,
            inspect.Parameter.VAR_KEYWORD,
        ):
            raise ToolSchemaError(
                "variadic parameters (*args/**kwargs) are not supported; "
                "declare explicit parameters"
            )
        annotation = hints.get(name, param.annotation)
        if annotation is ToolCallContext:
            continue
        param_schema = _schema_from_annotation(annotation)
        if param.default is not inspect.Parameter.empty:
            param_schema = dict(param_schema)
            param_schema["default"] = _jsonable_default(param.default)
        else:
            required.append(name)
        properties[name] = param_schema
    schema: dict[str, Any] = {
        "type": "object",
        "properties": properties,
        "additionalProperties": False,
    }
    if required:
        schema["required"] = required
    return schema


def _context_param_names(func: Callable[..., Any]) -> frozenset[str]:
    try:
        hints = get_type_hints(func, include_extras=True)
        signature = inspect.signature(func)
    except Exception:
        return frozenset()
    names: list[str] = []
    for name in signature.parameters:
        if name in ("self", "cls"):
            continue
        if hints.get(name) is ToolCallContext:
            names.append(name)
    return frozenset(names)


def _output_schema_from_signature(
    func: Callable[..., Any], meta: _ToolMeta
) -> dict[str, Any] | None:
    if meta.output_schema is not None:
        return meta.output_schema
    try:
        hints = get_type_hints(func, include_extras=True)
        signature = inspect.signature(func)
    except Exception as exc:
        raise ToolSchemaError(f"cannot resolve return type: {exc}") from exc
    annotation = hints.get("return", signature.return_annotation)
    if annotation is inspect.Signature.empty:
        return None
    return _schema_from_annotation(annotation)


@dataclass(frozen=True)
class _RegisteredTool:
    spec: ToolSpec
    controller: object
    method_name: str
    func: Callable[..., Any]
    signature: inspect.Signature
    context_params: frozenset[str]


class ToolRegistry:
    """显式注册的控制器工具集合；调用时复用控制器方法本身。"""

    def __init__(
        self,
        *,
        max_output_chars: int = DEFAULT_MAX_OUTPUT_CHARS,
        max_workers: int | None = None,
    ) -> None:
        self._tools: dict[str, _RegisteredTool] = {}
        self._lock = threading.RLock()
        self._listeners: list[Callable[[], None]] = []
        self._max_output_chars = max_output_chars
        workers = max_workers or min(8, (os.cpu_count() or 1) + 2)
        self._executor = ThreadPoolExecutor(
            max_workers=max(workers, 1), thread_name_prefix="axon-tool"
        )
        self._closed = False

    @property
    def max_output_chars(self) -> int:
        """Output truncation limit (0 disables truncation)."""
        return self._max_output_chars

    @max_output_chars.setter
    def max_output_chars(self, value: int) -> None:
        if value < 0:
            raise ValueError("max_output_chars must be >= 0")
        self._max_output_chars = value

    def register(
        self,
        controller: object,
        *,
        controller_id: str | None = None,
    ) -> list[ToolSpec]:
        """扫描控制器上的 ``@tool`` 方法并注册；返回本次注册的规格。"""
        raw_id = (
            controller_id
            or cast(str | None, getattr(controller, "__axon_controller_id__", None))
            or type(controller).__name__
        )
        namespace = _snake_case(raw_id) or "controller"
        registered: list[ToolSpec] = []
        to_add: dict[str, _RegisteredTool] = {}

        for method_name, member in inspect.getmembers(controller, predicate=callable):
            func = cast(Callable[..., Any], member)
            meta = _tool_meta(func)
            if meta is None:
                unbound = getattr(func, "__func__", None)
                if unbound is not None:
                    meta = _tool_meta(unbound)
            if meta is None:
                continue
            try:
                signature = inspect.signature(func)
            except (TypeError, ValueError) as exc:
                raise ToolSchemaError(
                    f"cannot inspect signature of {namespace}.{method_name}: {exc}"
                ) from exc
            tool_id = meta.id or f"{namespace}.{method_name}"
            if not tool_id or any(ch.isspace() for ch in tool_id):
                raise ToolSchemaError(f"invalid tool id: {tool_id!r}")
            title = meta.title or method_name
            description = meta.description
            if description is None:
                description = inspect.getdoc(func) or ""
            group = meta.group if meta.group is not None else namespace
            input_schema = _input_schema_from_signature(func, meta)
            output_schema = _output_schema_from_signature(func, meta)
            spec = ToolSpec(
                id=tool_id,
                title=title,
                description=description,
                input_schema=input_schema,
                output_schema=output_schema,
                group=group,
                dangerous=meta.dangerous,
                read_only=meta.read_only,
                destructive=meta.destructive,
                idempotent=meta.idempotent,
                open_world=meta.open_world,
                target=meta.target,
                timeout_ms=meta.timeout_ms,
            )
            if tool_id in to_add:
                raise ValueError(f"duplicate tool id: {tool_id}")
            to_add[tool_id] = _RegisteredTool(
                spec=spec,
                controller=controller,
                method_name=method_name,
                func=func,
                signature=signature,
                context_params=_context_param_names(func),
            )
            registered.append(spec)

        if to_add:
            with self._lock:
                for tool_id in to_add:
                    if tool_id in self._tools:
                        raise ValueError(f"duplicate tool id: {tool_id}")
                self._tools.update(to_add)
            self._notify()
        return registered

    def unregister(self, tool_id: str) -> bool:
        """移除一个工具；返回是否真的移除了。"""
        with self._lock:
            existed = self._tools.pop(tool_id, None) is not None
        if existed:
            self._notify()
        return existed

    def clear(self) -> None:
        """清空所有工具。"""
        with self._lock:
            existed = bool(self._tools)
            self._tools.clear()
        if existed:
            self._notify()

    def add_listener(self, callback: Callable[[], None]) -> None:
        """注册工具列表变化回调（适配器用它发 list_changed）。"""
        with self._lock:
            self._listeners.append(callback)

    def _notify(self) -> None:
        with self._lock:
            listeners = list(self._listeners)
        for callback in listeners:
            try:
                callback()
            except Exception:
                # 通知失败不能破坏工具注册本身。
                continue

    def list_tools(self, groups: Iterable[str] | None = None) -> list[ToolSpec]:
        """列出工具（可按分组过滤，结果按 id 排序保证稳定）。"""
        allowed = set(groups) if groups is not None else None
        with self._lock:
            specs = [
                item.spec
                for item in self._tools.values()
                if allowed is None or item.spec.group in allowed
            ]
        return sorted(specs, key=lambda spec: spec.id)

    def get(self, tool_id: str) -> ToolSpec:
        """取一个工具的规格；不存在抛 ToolNotFoundError。"""
        with self._lock:
            item = self._tools.get(tool_id)
        if item is None:
            raise ToolNotFoundError(f"tool not found: {tool_id}")
        return item.spec

    def invoke(
        self,
        tool_id: str,
        arguments: Mapping[str, Any] | None = None,
        *,
        context: ToolCallContext | None = None,
        timeout_ms: int | None = None,
    ) -> ToolResult:
        """校验参数并调用控制器方法。

        未知工具 / 参数不合法分别抛 ToolNotFoundError / ToolArgumentError；工具自身
        抛出的异常、超时、取消都折成 ``ToolResult(is_error=True)``，不向适配器泄露
        traceback。
        """
        if self._closed:
            raise ToolError("tool registry is closed")
        with self._lock:
            item = self._tools.get(tool_id)
        if item is None:
            raise ToolNotFoundError(f"tool not found: {tool_id}")
        if arguments is None:
            args: dict[str, Any] = {}
        elif isinstance(arguments, Mapping):
            args = dict(arguments)
        else:
            raise ToolArgumentError("arguments must be an object")
        ctx = context or ToolCallContext()
        if ctx.cancelled():
            return ToolResult.error("Cancelled")
        _validate_arguments(args, item.spec.input_schema)
        if timeout_ms is not None and timeout_ms < 0:
            raise ToolArgumentError("timeout_ms must be >= 0")
        timeout = timeout_ms if timeout_ms is not None else item.spec.timeout_ms
        if timeout is not None and timeout < 0:
            raise ToolSchemaError(f"tool {tool_id} has negative timeout_ms")

        def run() -> Any:
            return _call_method(
                item.func,
                item.signature,
                args,
                ctx,
                item.context_params,
            )

        future = self._executor.submit(run)
        try:
            if timeout is None:
                value = future.result()
            else:
                try:
                    value = future.result(timeout=timeout / 1000.0)
                except FuturesTimeoutError:
                    ctx.cancel()
                    return ToolResult.error(
                        f"TimeoutError: tool {tool_id} timed out after {timeout} ms"
                    )
        except Exception as exc:
            return ToolResult.error(f"{type(exc).__name__}: {exc}")
        if ctx.cancelled():
            return ToolResult.error("Cancelled")
        return _to_result(value, self._max_output_chars)

    def close(self) -> None:
        """关闭调用线程池。"""
        if not self._closed:
            self._closed = True
            self._executor.shutdown(wait=False, cancel_futures=True)


def _call_method(
    func: Callable[..., Any],
    signature: inspect.Signature,
    arguments: Mapping[str, Any],
    context: ToolCallContext,
    context_params: frozenset[str],
) -> Any:
    positional: list[Any] = []
    keyword: dict[str, Any] = {}
    for name, param in signature.parameters.items():
        if name in context_params:
            value = context
        elif name in arguments:
            value = arguments[name]
        else:
            continue
        if param.kind is inspect.Parameter.POSITIONAL_ONLY:
            positional.append(value)
        else:
            keyword[name] = value
    result = func(*positional, **keyword)
    if inspect.isawaitable(result):

        async def await_result() -> Any:
            return await result

        return asyncio.run(await_result())
    return result


def _json_default(value: Any) -> Any:
    if isinstance(value, enum.Enum):
        return value.value
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return dataclasses.asdict(value)
    if isinstance(value, (set, frozenset)):
        return sorted(value, key=str)
    if isinstance(value, (datetime.datetime, datetime.date, datetime.time)):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def _to_result(value: Any, max_output_chars: int) -> ToolResult:
    if isinstance(value, ToolResult):
        result = value
    elif isinstance(value, str):
        result = ToolResult(text=value)
    else:
        try:
            text = json.dumps(value, ensure_ascii=False, default=_json_default)
        except Exception:
            text = str(value)
        structured: Any = None
        if text.lstrip().startswith("{"):
            try:
                parsed = json.loads(text)
                if isinstance(parsed, dict):
                    structured = parsed
            except ValueError:
                structured = None
        result = ToolResult(text=text, structured=structured)
    if max_output_chars > 0 and len(result.text) > max_output_chars:
        result = ToolResult(
            text=result.text[:max_output_chars] + "\n...[truncated]",
            structured=result.structured,
            is_error=result.is_error,
        )
    return result


def _validate_arguments(arguments: dict[str, Any], schema: Mapping[str, Any]) -> None:
    _validate_value(arguments, schema, "$")


def _validate_value(value: Any, schema: Mapping[str, Any], path: str) -> None:
    if not schema:
        return
    if "anyOf" in schema:
        variants = schema["anyOf"]
        if isinstance(variants, list):
            for variant in variants:
                if isinstance(variant, Mapping):
                    try:
                        _validate_value(value, variant, path)
                        return
                    except ToolArgumentError:
                        continue
            raise ToolArgumentError(f"{path}: value does not match any allowed type")
    expected = schema.get("type")
    if isinstance(expected, str):
        _check_type(value, expected, path)
    elif isinstance(expected, list):
        matched = False
        for option in expected:
            if isinstance(option, str):
                try:
                    _check_type(value, option, path)
                    matched = True
                    break
                except ToolArgumentError:
                    continue
        if not matched:
            raise ToolArgumentError(f"{path}: invalid type")
    if "enum" in schema:
        options = schema["enum"]
        if isinstance(options, list) and value not in options:
            raise ToolArgumentError(f"{path}: value is not one of the allowed values")
    if isinstance(value, dict):
        required = schema.get("required")
        if isinstance(required, list):
            for name in required:
                if isinstance(name, str) and name not in value:
                    raise ToolArgumentError(f"{path}.{name}: required argument is missing")
        properties = schema.get("properties")
        props = properties if isinstance(properties, Mapping) else {}
        for name, item in value.items():
            if not isinstance(name, str):
                raise ToolArgumentError(f"{path}: object keys must be strings")
            if name in props:
                sub_schema = props[name]
                if isinstance(sub_schema, Mapping):
                    _validate_value(item, sub_schema, f"{path}.{name}")
            else:
                additional = schema.get("additionalProperties", True)
                if additional is False:
                    raise ToolArgumentError(f"{path}.{name}: unknown argument")
                if isinstance(additional, Mapping):
                    _validate_value(item, additional, f"{path}.{name}")
    if isinstance(value, list) and "items" in schema:
        item_schema = schema["items"]
        if isinstance(item_schema, Mapping):
            for index, item in enumerate(value):
                _validate_value(item, item_schema, f"{path}[{index}]")


def _check_type(value: Any, expected: str, path: str) -> None:
    valid = True
    if expected == "object":
        valid = isinstance(value, dict)
    elif expected == "array":
        valid = isinstance(value, list)
    elif expected == "string":
        valid = isinstance(value, str)
    elif expected == "boolean":
        valid = isinstance(value, bool)
    elif expected == "integer":
        valid = isinstance(value, int) and not isinstance(value, bool)
    elif expected == "number":
        valid = isinstance(value, (int, float)) and not isinstance(value, bool)
    elif expected == "null":
        valid = value is None
    if not valid:
        raise ToolArgumentError(
            f"{path}: expected {expected}, got {type(value).__name__}"
        )


__all__ = [
    "ToolArgumentError",
    "ToolCallContext",
    "ToolError",
    "ToolNotFoundError",
    "ToolRegistry",
    "ToolResult",
    "ToolSchemaError",
    "ToolSpec",
    "tool",
]
