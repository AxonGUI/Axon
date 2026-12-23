"""把前端抽取器给出的 TypeScript 类型文本解析成中性类型节点。

前端控制器（``extract_js.mjs``）的成员类型是 TS 文本；Python 存根、Rust 客户端、
Go 客户端都吃同一份中性树，避免各写一套解析。
"""

from __future__ import annotations

import re
from typing import Any

_IDENT = re.compile(r"^[A-Za-z_$][A-Za-z0-9_$]*$")
_NUM = re.compile(r"^-?\d+(?:\.\d+)?$")
_SCALARS: dict[str, dict[str, Any]] = {
    "number": {"t": "number"},
    "string": {"t": "string"},
    "boolean": {"t": "boolean"},
    "bool": {"t": "boolean"},
    "null": {"t": "null"},
    "undefined": {"t": "null"},
    "void": {"t": "null"},
    "any": {"t": "any"},
    "unknown": {"t": "unknown"},
    "never": {"t": "unknown"},
    "object": {"t": "object", "props": []},
    "bigint": {"t": "number"},
}


def parse_type(text: str | None) -> dict[str, Any]:
    """TS 类型文本 → 中性类型节点；认不出来返回 ``unknown``。"""
    if not text:
        return {"t": "unknown"}
    raw = text.strip()
    while raw.endswith(";") or raw.endswith(","):
        raw = raw[:-1].strip()
    if not raw:
        return {"t": "unknown"}

    # Promise<T> / Readonly<Promise<T>>
    m = _generic(raw, ("Promise", "Readonly"))
    if m:
        return parse_type(m[1])

    parts = _split_top(raw, "|")
    if len(parts) > 1:
        nodes = [parse_type(p) for p in parts]
        return {"t": "union", "of": nodes}

    if "&" in raw:
        # 交叉类型只对对象有意义；简化成 unknown，避免生成错误的必填字段
        return {"t": "unknown"}

    if raw.endswith("[]"):
        return {"t": "array", "of": parse_type(raw[:-2])}

    m = _generic(raw, ("Array", "ReadonlyArray"))
    if m:
        return {"t": "array", "of": parse_type(m[1])}

    m = _generic(raw, ("Record",))
    if m:
        args = _split_top(m[1], ",")
        if len(args) == 2:
            key = parse_type(args[0])
            value = parse_type(args[1])
            if key.get("t") == "string":
                return {"t": "record", "value": value}
            return {"t": "map", "key": key, "value": value}
        return {"t": "record", "value": {"t": "unknown"}}

    if raw.startswith("(") and raw.endswith(")"):
        return parse_type(raw[1:-1])

    if raw.startswith("{") and raw.endswith("}"):
        inner = raw[1:-1].strip()
        if not inner:
            return {"t": "record", "value": {"t": "unknown"}}
        props: list[dict[str, Any]] = []
        for piece in _split_top(inner, ";,"):
            piece = piece.strip()
            if not piece:
                continue
            if piece.startswith("[") and "]" in piece and ":" in piece:
                # 索引签名 [key: string]: T
                rest = piece.split("]", 1)[1].lstrip(":").strip()
                return {"t": "record", "value": parse_type(rest)}
            field, sep, ftype = piece.partition(":")
            if not sep:
                continue
            field = field.strip()
            optional = field.endswith("?")
            if optional:
                field = field[:-1].strip()
            if (field.startswith('"') and field.endswith('"')) or (
                field.startswith("'") and field.endswith("'")
            ):
                field = field[1:-1]
            props.append({"name": field, "type": parse_type(ftype.strip()), "optional": optional})
        return {"t": "object", "props": props}

    if raw.startswith("[") and raw.endswith("]"):
        inner = raw[1:-1].strip()
        if not inner:
            return {"t": "tuple", "of": []}
        return {"t": "tuple", "of": [parse_type(p) for p in _split_top(inner, ",")]}

    lowered = raw.lower()
    if lowered in _SCALARS:
        return dict(_SCALARS[lowered])

    if (raw.startswith('"') and raw.endswith('"')) or (raw.startswith("'") and raw.endswith("'")):
        return {"t": "literal", "value": raw[1:-1]}
    if _NUM.match(raw):
        return {"t": "literal", "value": float(raw) if "." in raw else int(raw)}
    if raw in ("true", "false"):
        return {"t": "literal", "value": raw == "true"}

    return {"t": "unknown"}


def _generic(text: str, names: tuple[str, ...]) -> tuple[str, str] | None:
    """匹配 ``Name<...>`` 并返回 ``(name, inner)``。"""
    lt = text.find("<")
    if lt <= 0 or not text.endswith(">"):
        return None
    name = text[:lt].strip()
    if name not in names:
        return None
    # 确保最外层 <> 配对到结尾
    depth = 0
    for i, ch in enumerate(text[lt:], start=lt):
        if ch == "<":
            depth += 1
        elif ch == ">":
            depth -= 1
            if depth == 0 and i != len(text) - 1:
                return None
    return name, text[lt + 1 : -1].strip()


def _split_top(text: str, seps: str) -> list[str]:
    """按顶层分隔符切分（忽略 <>{}()[] 与字符串里的分隔符）。"""
    parts: list[str] = []
    depth = 0
    quote = ""
    current: list[str] = []
    for ch in text:
        if quote:
            current.append(ch)
            if ch == quote:
                quote = ""
            continue
        if ch in ('"', "'", "`"):
            quote = ch
            current.append(ch)
            continue
        if ch in "<{([":
            depth += 1
        elif ch in ">})]":
            depth -= 1
        if ch in seps and depth == 0:
            parts.append("".join(current))
            current = []
            continue
        current.append(ch)
    if current:
        parts.append("".join(current))
    return [part.strip() for part in parts if part.strip()]


def is_nullable(node: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
    """拆出 ``T | null``：返回 (是否可空, T)。"""
    if node.get("t") != "union":
        return False, node
    items = node.get("of", [])
    non_null = [item for item in items if item.get("t") != "null"]
    if len(non_null) == len(items):
        return False, node
    if len(non_null) == 1:
        return True, non_null[0]
    return True, {"t": "union", "of": non_null}
