"""从 Go 控制器源码提取类型 schema。

Go SDK 用反射在运行时发现控制器，类型元数据不在产物里；这里直接扫源码：
注册调用（``axonmygo.New(..., &Greeter{})`` 等）定位控制器，结构体字段与导出方法映射到
中性类型节点。没有注册调用时退回「带导出方法的导出结构体」。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .schema import SchemaError, package_version

_IDENT = re.compile(r"[A-Za-z_]\w*")
_STRUCT = re.compile(r"\btype\s+([A-Za-z_]\w*)\s+struct\s*\{")
_ALIAS = re.compile(r"\btype\s+([A-Za-z_]\w*)\s+(?!struct\b)([^\n]+)")
_METHOD = re.compile(
    r"\bfunc\s*\(\s*(?:[A-Za-z_]\w*\s+)?\*?([A-Za-z_]\w*)\s*\)\s*([A-Za-z_]\w*)\s*\("
)
_REG_CALL = re.compile(
    r"\b(?:axonmygo|axon)\.(?:New|NewHost|NewHostWithCodec|Serve|Register)\s*\("
)


def extract_go(source: Path, *, version: str | None = None) -> dict[str, Any]:
    """扫描一个文件或目录下的 ``.go``，返回 schema。"""
    files = _files(source)
    if not files:
        raise SchemaError(f"没有在 {source} 找到 .go 文件")
    texts: list[str] = []
    for path in files:
        try:
            texts.append(_strip_comments(path.read_text(encoding="utf-8")))
        except OSError as exc:
            raise SchemaError(f"读取 {path} 失败: {exc}") from exc

    structs: dict[str, list[dict[str, Any]]] = {}
    aliases: dict[str, str] = {}
    for text in texts:
        _collect_types(text, structs, aliases)

    methods: dict[str, list[dict[str, Any]]] = {}
    for text in texts:
        _collect_methods(text, structs, aliases, methods)

    registered: list[str] = []
    for text in texts:
        for m in _REG_CALL.finditer(text):
            close = _match_pair(text, m.end() - 1, "(", ")")
            if close == -1:
                continue
            args = text[m.end() : close]
            for type_name in re.findall(r"&?\s*([A-Z]\w*)\s*\{\s*\}", args):
                if type_name not in registered:
                    registered.append(type_name)
    if not registered:
        registered = sorted(
            name for name, fields in structs.items() if name[:1].isupper() and methods.get(name)
        )

    controllers: list[dict[str, Any]] = []
    for cid in sorted(set(registered)):
        if cid not in structs and cid not in methods:
            continue
        props: list[dict[str, Any]] = []
        for field in structs.get(cid, []):
            props.append(
                {
                    "name": field["axon"] or _lower_first(field["go_name"]),
                    "type": _go_node(field["type"], structs, aliases, 0),
                }
            )
        ms = sorted(methods.get(cid, []), key=lambda item: item["name"])
        controllers.append(
            {
                "id": cid,
                "webs": ["*"],
                "methods": ms,
                "properties": sorted(props, key=lambda item: item["name"]),
            }
        )
    return {
        "schemaVersion": 1,
        "axonVersion": version if version is not None else package_version(),
        "controllers": controllers,
    }


def _files(source: Path) -> list[Path]:
    if source.is_file():
        return [source] if source.suffix == ".go" else []
    if not source.is_dir():
        return []
    out: list[Path] = []
    for p in sorted(source.rglob("*.go")):
        if p.name.endswith("_test.go"):
            continue
        if any(part in {"vendor", ".git", "node_modules"} for part in p.parts):
            continue
        out.append(p)
    return out


def _strip_comments(text: str) -> str:
    out = list(text)
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            while i < n and text[i] != "\n":
                out[i] = " "
                i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            out[i] = out[i + 1] = " "
            i += 2
            while i < n:
                if text[i] == "*" and i + 1 < n and text[i + 1] == "/":
                    out[i] = out[i + 1] = " "
                    i += 2
                    break
                if text[i] != "\n":
                    out[i] = " "
                i += 1
            continue
        if ch == "`":
            i += 1
            while i < n:
                if text[i] == "`":
                    i += 1
                    break
                i += 1
            continue
        if ch == '"':
            i += 1
            while i < n:
                if text[i] == "\\":
                    i += 2
                    continue
                if text[i] == '"':
                    i += 1
                    break
                i += 1
            continue
        if ch == "'":
            i += 1
            while i < n:
                if text[i] == "\\":
                    i += 2
                    continue
                if text[i] == "'":
                    i += 1
                    break
                i += 1
            continue
        i += 1
    return "".join(out)


def _collect_types(
    text: str,
    structs: dict[str, list[dict[str, Any]]],
    aliases: dict[str, str],
) -> None:
    for m in _STRUCT.finditer(text):
        name = m.group(1)
        open_at = m.end() - 1
        close_at = _match_pair(text, open_at, "{", "}")
        if close_at == -1:
            continue
        body = text[open_at + 1 : close_at]
        fields: list[dict[str, Any]] = []
        for line in _split_lines(body):
            line = line.strip()
            if not line or line.startswith("//"):
                continue
            tag = ""
            tm = re.search(r"`([^`]*)`", line)
            if tm:
                tag = tm.group(1)
                line = (line[: tm.start()] + line[tm.end() :]).strip()
            fm = re.match(r"^([A-Za-z_]\w*(?:\s*,\s*[A-Za-z_]\w*)*)\s+(.+)$", line)
            if not fm:
                continue  # 嵌入字段
            names = [p.strip() for p in fm.group(1).split(",") if p.strip()]
            type_part = fm.group(2).strip()
            for fname in names:
                if not fname[:1].isupper():
                    continue
                axon_tag = _tag_value(tag, "axon")
                json_tag = _tag_value(tag, "json")
                if axon_tag == "-":
                    continue
                fields.append(
                    {
                        "go_name": fname,
                        "axon": axon_tag.split(",")[0] if axon_tag else "",
                        "json": json_tag.split(",")[0] if json_tag else "",
                        "type": type_part,
                    }
                )
        structs[name] = fields
    for m in _ALIAS.finditer(text):
        name = m.group(1)
        if name in structs:
            continue
        rest = m.group(2).strip()
        if rest and not rest.startswith("//"):
            aliases[name] = rest.split()[0] if " " in rest else rest


def _collect_methods(
    text: str,
    structs: dict[str, list[dict[str, Any]]],
    aliases: dict[str, str],
    methods: dict[str, list[dict[str, Any]]],
) -> None:
    for m in _METHOD.finditer(text):
        recv, name = m.group(1), m.group(2)
        if not name[:1].isupper():
            continue
        p_open = m.end() - 1
        p_close = _match_pair(text, p_open, "(", ")")
        if p_close == -1:
            continue
        params_text = text[p_open + 1 : p_close]
        j = p_close + 1
        while j < len(text) and text[j].isspace():
            j += 1
        # 返回类型直到 { 或换行（接口方法）
        k = j
        depth = 0
        while k < len(text):
            ch = text[k]
            if ch in "([{":
                if ch == "{" and depth == 0:
                    break
                depth += 1
            elif ch in ")]}":
                if depth == 0:
                    break
                depth -= 1
            elif ch == "\n" and depth == 0:
                break
            k += 1
        ret_text = text[j:k].strip()
        params = _parse_params(params_text, structs, aliases)
        ret = _return_node(ret_text, structs, aliases)
        entry = {
            "name": _lower_first(name),
            "async": False,
            "params": params,
            "returns": ret,
        }
        methods.setdefault(recv, []).append(entry)


def _parse_params(
    text: str, structs: dict[str, list[dict[str, Any]]], aliases: dict[str, str]
) -> list[dict[str, Any]]:
    params: list[dict[str, Any]] = []
    pending: list[str] = []
    for piece in _split_top(text, ","):
        piece = piece.strip()
        if not piece:
            continue
        parts = piece.split(None, 1)
        if len(parts) == 2:
            pname, ptype = parts[0], parts[1].strip()
            names = pending + [pname]
            pending = []
            for one in names:
                variadic = ptype.startswith("...")
                actual = ptype[3:] if variadic else ptype
                node = _go_node(actual, structs, aliases, 0)
                param: dict[str, Any] = {
                    "name": one,
                    "type": {"t": "array", "of": node} if variadic else node,
                    "optional": False,
                }
                if variadic:
                    param["variadic"] = True
                params.append(param)
        elif _IDENT.fullmatch(piece):
            pending.append(piece)
        else:
            # 无名参数（只有类型）：按位置命名
            node = _go_node(piece, structs, aliases, 0)
            params.append(
                {
                    "name": f"arg{len(params) + 1}",
                    "type": node,
                    "optional": False,
                }
            )
    return params


def _return_node(
    text: str, structs: dict[str, list[dict[str, Any]]], aliases: dict[str, str]
) -> dict[str, Any]:
    if not text:
        return {"t": "null"}
    if text.startswith("(") and text.endswith(")"):
        parts = _split_top(text[1:-1], ",")
        while parts and _strip_ptr(parts[-1]) == "error":
            parts.pop()
        if not parts:
            return {"t": "null"}
        return _go_node(parts[0], structs, aliases, 0)
    if _strip_ptr(text) == "error":
        return {"t": "null"}
    return _go_node(text, structs, aliases, 0)


def _go_node(
    type_text: str,
    structs: dict[str, list[dict[str, Any]]],
    aliases: dict[str, str],
    depth: int,
) -> dict[str, Any]:
    text = type_text.strip()
    if not text:
        return {"t": "null"}
    if text.startswith("*"):
        inner = _go_node(text[1:], structs, aliases, depth)
        return {"t": "union", "of": [inner, {"t": "null"}]}
    if text.startswith("[]"):
        return {"t": "array", "of": _go_node(text[2:], structs, aliases, depth)}
    m = re.match(r"^\[(\d*)\](.+)$", text)
    if m:
        return {"t": "array", "of": _go_node(m.group(2), structs, aliases, depth)}
    if text.startswith("map["):
        close = _match_bracket(text, 4)
        if close != -1:
            key_text = text[4:close]
            val_text = text[close + 1 :]
            key = _go_node(key_text, structs, aliases, depth)
            val = _go_node(val_text, structs, aliases, depth)
            if key.get("t") == "string":
                return {"t": "record", "value": val}
            return {"t": "map", "key": key, "value": val}
    if text.startswith("interface{") or text == "any":
        return {"t": "any"}
    if text.startswith("chan ") or text.startswith("<-chan ") or text.startswith("func("):
        return {"t": "unknown"}
    short = text.split(".")[-1]
    if text == "interface{}":
        return {"t": "any"}
    if short in ("string",):
        return {"t": "string"}
    if short == "bool":
        return {"t": "boolean"}
    if short in (
        "int", "int8", "int16", "int32", "int64",
        "uint", "uint8", "uint16", "uint32", "uint64", "uintptr",
        "byte", "rune", "float32", "float64", "complex64", "complex128",
    ):
        return {"t": "number"}
    if text in ("time.Time", "Time"):
        return {"t": "string"}
    if text in ("json.RawMessage", "RawMessage", "json.Number"):
        return {"t": "any"}
    if text == "error":
        return {"t": "unknown"}
    if text in aliases and depth < 4:
        return _go_node(aliases[text], structs, aliases, depth + 1)
    if text in structs and depth < 4:
        return {
            "t": "object",
            "props": [
                {
                    "name": field["json"] or field["go_name"],
                    "type": _go_node(field["type"], structs, aliases, depth + 1),
                    "optional": False,
                }
                for field in structs[text]
            ],
        }
    return {"t": "unknown"}


def _split_lines(body: str) -> list[str]:
    lines: list[str] = []
    cur: list[str] = []
    in_tag = False
    for ch in body:
        if ch == "`":
            in_tag = not in_tag
            cur.append(ch)
            continue
        if ch in "\n;" and not in_tag:
            lines.append("".join(cur))
            cur = []
            continue
        cur.append(ch)
    if cur:
        lines.append("".join(cur))
    return lines


def _tag_value(tag: str, key: str) -> str | None:
    m = re.search(rf'\b{key}:"([^"]*)"', tag)
    return m.group(1) if m else None


def _lower_first(name: str) -> str:
    return name[:1].lower() + name[1:] if name else name


def _strip_ptr(text: str) -> str:
    return text.strip().lstrip("*")


def _split_top(text: str, sep: str) -> list[str]:
    parts: list[str] = []
    depth = 0
    current: list[str] = []
    quote = ""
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
        if ch in "([{<":
            depth += 1
        elif ch in ")]}>":
            depth -= 1
        if ch == sep and depth == 0:
            parts.append("".join(current))
            current = []
            continue
        current.append(ch)
    if current:
        parts.append("".join(current))
    return [p.strip() for p in parts if p.strip()]


def _match_pair(text: str, start: int, open_ch: str, close_ch: str) -> int:
    depth = 0
    quote = ""
    i = start
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = ""
            i += 1
            continue
        if ch in ('"', "'", "`"):
            quote = ch
            i += 1
            continue
        if ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def _match_bracket(text: str, start: int) -> int:
    return _match_pair(text, start, "[", "]")
