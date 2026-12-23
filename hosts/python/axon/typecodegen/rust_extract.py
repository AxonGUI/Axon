"""从 Rust 控制器源码提取类型 schema。

Rust 的 ``#[axon::controller]`` 宏只生成运行时代码，不产出类型元数据；这里直接扫源码：
``#[axon::controller] impl X`` 里的 ``#[axon]`` 方法/属性（``get``/``set``/``name``），
参数与返回类型映射到中性类型节点，字段类型表用于解析自定义结构体。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .schema import SchemaError, package_version

_ATTR_CTRL = re.compile(r"#\s*\[\s*(?:[A-Za-z_]\w*\s*::\s*)*controller(?:\s*\([^]]*\))?\s*\]")
_IDENT = re.compile(r"[A-Za-z_]\w*")
_FN = re.compile(r"\b(?:async\s+)?fn\s+([A-Za-z_]\w*)")
_STRUCT = re.compile(r"\bstruct\s+([A-Za-z_]\w*)(?:\s*<[^>{}]*>)?\s*\{")


def extract_rust(source: Path, *, version: str | None = None) -> dict[str, Any]:
    """扫描一个文件或目录下的 ``.rs``，返回 schema。"""
    files = _files(source)
    if not files:
        raise SchemaError(f"没有在 {source} 找到 .rs 文件")
    texts: list[str] = []
    for path in files:
        try:
            texts.append(_strip_comments(path.read_text(encoding="utf-8")))
        except OSError as exc:
            raise SchemaError(f"读取 {path} 失败: {exc}") from exc
    structs: dict[str, dict[str, Any]] = {}
    for text in texts:
        _collect_structs(text, structs)

    controllers: dict[str, dict[str, Any]] = {}
    for text in texts:
        for m in _ATTR_CTRL.finditer(text):
            parsed = _parse_impl(text, m.end(), structs)
            if parsed is None:
                continue
            cid, methods, props = parsed
            if cid in controllers:
                raise SchemaError(f"Rust 控制器 {cid} 出现了多次")
            controllers[cid] = {
                "id": cid,
                "webs": ["*"],
                "methods": sorted(methods, key=lambda item: item["name"]),
                "properties": sorted(props, key=lambda item: item["name"]),
            }
    return {
        "schemaVersion": 1,
        "axonVersion": version if version is not None else package_version(),
        "controllers": sorted(controllers.values(), key=lambda c: c["id"]),
    }


def _files(source: Path) -> list[Path]:
    if source.is_file():
        return [source] if source.suffix == ".rs" else []
    if not source.is_dir():
        return []
    return sorted(
        p
        for p in source.rglob("*.rs")
        if not any(part in {"target", ".git", "node_modules"} for part in p.parts)
    )


def _strip_comments(text: str) -> str:
    """把注释替换成空格，保留字符串/字符字面量与长度。"""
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
            depth = 1
            out[i] = out[i + 1] = " "
            i += 2
            while i < n and depth:
                if text[i] == "/" and i + 1 < n and text[i + 1] == "*":
                    depth += 1
                    out[i] = out[i + 1] = " "
                    i += 2
                elif text[i] == "*" and i + 1 < n and text[i + 1] == "/":
                    depth -= 1
                    out[i] = out[i + 1] = " "
                    i += 2
                else:
                    if text[i] != "\n":
                        out[i] = " "
                    i += 1
            continue
        if ch == "r" and i + 1 < n and text[i + 1] in ('"', "#"):
            j = i + 1
            hashes = 0
            while j < n and text[j] == "#":
                hashes += 1
                j += 1
            if j < n and text[j] == '"':
                end = '"' + "#" * hashes
                k = text.find(end, j + 1)
                if k != -1:
                    i = k + len(end)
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
            if i + 2 < n and (text[i + 1] == "\\" or text[i + 2] == "'"):
                # 字符字面量
                j = i + 1
                if text[j] == "\\":
                    j += 2
                else:
                    j += 1
                if j < n and text[j] == "'":
                    i = j + 1
                    continue
            i += 1
            while i < n and (text[i].isalnum() or text[i] == "_"):
                i += 1
            continue
        i += 1
    return "".join(out)


def _match_brace(text: str, start: int) -> int:
    """返回与 text[start] == '{' 配对的 '}' 下标；找不到返回 -1。"""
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
        if ch in ('"', "'"):
            quote = ch
            i += 1
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def _collect_structs(text: str, structs: dict[str, dict[str, Any]]) -> None:
    for m in _STRUCT.finditer(text):
        name = m.group(1)
        open_at = m.end() - 1
        close_at = _match_brace(text, open_at)
        if close_at == -1:
            continue
        body = text[open_at + 1 : close_at]
        fields: list[dict[str, Any]] = []
        for piece in _split_top(body, ","):
            piece = piece.strip()
            if not piece or piece.startswith("#"):
                if "#[" in piece and ":" in piece:
                    piece = re.sub(r"#\[[^\]]*\]", "", piece, count=1).strip()
                else:
                    continue
            # 去掉字段上的属性
            while piece.startswith("#["):
                end = piece.find("]")
                if end == -1:
                    break
                piece = piece[end + 1 :].strip()
            if piece.startswith("pub"):
                piece = piece[3:].strip()
            if piece.startswith("pub("):
                piece = piece[piece.find(")") + 1 :].strip()
            field, sep, ftype = _partition_top(piece, ":")
            if not sep:
                continue
            fname = _last_ident(field)
            if not fname:
                continue
            fields.append({"name": fname, "type": _rust_node(ftype.strip(), {}, 0)})
        structs[name] = {"kind": "object", "props": fields}


def _parse_impl(
    text: str, start: int, structs: dict[str, dict[str, Any]]
) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]]] | None:
    m = re.match(
        r"\s*(?:#\s*\[[^\]]*\]\s*)*impl\b\s*(?:<[^>]*>\s*)?(?:[A-Za-z_]\w*\s*::\s*)*([A-Za-z_]\w*)",
        text[start:],
    )
    if not m:
        return None
    cid = m.group(1)
    brace = text.find("{", start + m.end())
    if brace == -1:
        return None
    end = _match_brace(text, brace)
    if end == -1:
        return None
    body = text[brace + 1 : end]

    methods: list[dict[str, Any]] = []
    props: dict[str, dict[str, Any]] = {}
    i = 0
    n = len(body)
    pending_attrs: list[str] = []
    while i < n:
        ch = body[i]
        if ch.isspace():
            i += 1
            continue
        if body.startswith("#[", i):
            close = _match_bracket(body, i + 1)
            if close == -1:
                break
            pending_attrs.append(body[i + 2 : close].strip())
            i = close + 1
            continue
        fn = _FN.match(body, i)
        if fn:
            name = fn.group(1)
            p_open = body.find("(", fn.end())
            if p_open == -1:
                break
            p_close = _match_paren(body, p_open)
            if p_close == -1:
                break
            params_text = body[p_open + 1 : p_close]
            rest_start = p_close + 1
            # 找返回类型直到 { 或 ;
            j = rest_start
            while j < n and body[j].isspace():
                j += 1
            ret_text = ""
            if body.startswith("->", j):
                k = j + 2
                angle = 0
                while k < n:
                    c = body[k]
                    if c in "<([":
                        angle += 1
                    elif c in ">)]":
                        angle -= 1
                    elif c == "{" and angle == 0:
                        break
                    elif c == ";" and angle == 0:
                        break
                    k += 1
                ret_text = body[j + 2 : k].strip()
                j = k
            if j < n and body[j] == "{":
                close = _match_brace(body, j)
                i = close + 1 if close != -1 else n
            else:
                semi = body.find(";", j)
                i = semi + 1 if semi != -1 else n
            attrs = pending_attrs
            pending_attrs = []
            axon_attrs = [a for a in attrs if _is_axon_attr(a)]
            if not axon_attrs:
                continue
            spec: dict[str, str] = {}
            for attr in axon_attrs:
                spec.update(_attr_values(attr))
            call_name = spec.get("name", name)
            params = _parse_params(params_text, structs)
            ret = _rust_node(ret_text, structs, 0) if ret_text else {"t": "null"}
            if "get" in spec or "set" in spec:
                prop_name = spec.get("get") or spec.get("set")
                if not prop_name:
                    continue
                entry = props.setdefault(prop_name, {"name": prop_name, "type": {"t": "unknown"}})
                if "get" in spec:
                    entry["type"] = ret
                elif params:
                    entry["type"] = params[0]["type"]
                continue
            methods.append(
                {
                    "name": call_name,
                    "async": False,
                    "params": [
                        {
                            "name": p["name"],
                            "type": p["type"],
                            "optional": False,
                        }
                        for p in params
                    ],
                    "returns": ret,
                }
            )
            continue
        # 跳过其它 impl 项（const/type 等）到下一个顶层分号或花括号块
        semi = body.find(";", i)
        brace2 = body.find("{", i)
        if brace2 != -1 and (semi == -1 or brace2 < semi):
            close = _match_brace(body, brace2)
            i = close + 1 if close != -1 else n
        elif semi != -1:
            i = semi + 1
        else:
            break
    return cid, methods, list(props.values())


def _is_axon_attr(attr: str) -> bool:
    stripped = attr.strip()
    return stripped == "axon" or stripped.startswith("axon(") or stripped.startswith("axon::")


def _attr_values(attr: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for key, value in re.findall(r'(\w+)\s*=\s*"((?:[^"\\]|\\.)*)"', attr):
        out[key] = value.replace('\\"', '"').replace("\\\\", "\\")
    return out


def _parse_params(text: str, structs: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    params: list[dict[str, Any]] = []
    for piece in _split_top(text, ","):
        piece = piece.strip()
        if not piece or re.fullmatch(r"&?\s*(?:mut\s+)?self", piece):
            continue
        while piece.startswith("#["):
            end = piece.find("]")
            if end == -1:
                break
            piece = piece[end + 1 :].strip()
        name_part, sep, type_part = _partition_top(piece, ":")
        if not sep:
            continue
        pattern = name_part.strip()
        pattern = re.sub(r"^(?:mut|ref)\s+", "", pattern).strip()
        pname = _last_ident(pattern) or "arg"
        ptype = type_part.strip()
        variadic = False
        if ptype.startswith("..."):
            variadic = True
            ptype = ptype[3:]
        node = _rust_node(ptype, structs, 0)
        param: dict[str, Any] = {"name": pname, "type": node, "optional": False}
        if variadic:
            param["variadic"] = True
        params.append(param)
    return params


def _rust_node(type_text: str, structs: dict[str, dict[str, Any]], depth: int = 0) -> dict[str, Any]:
    text = type_text.strip()
    if not text:
        return {"t": "null"}
    # 去引用/生命周期/mut
    text = re.sub(r"&\s*(?:'[A-Za-z_]\w*\s*)?(?:mut\s+)?", "", text).strip()
    text = re.sub(r"^(?:mut\s+)+", "", text)
    if text in ("()",):
        return {"t": "null"}
    if text.startswith("(") and text.endswith(")"):
        inner = text[1:-1].strip()
        if not inner:
            return {"t": "null"}
        parts = _split_top(inner, ",")
        if len(parts) == 1 and not inner.rstrip().endswith(","):
            return _rust_node(parts[0], structs, depth)
        return {"t": "tuple", "of": [_rust_node(p, structs, depth) for p in parts]}
    if text.startswith("[") and text.endswith("]"):
        inner = text[1:-1]
        elem, sep, _ = _partition_top(inner, ";")
        return {"t": "array", "of": _rust_node(elem if sep else inner, structs, depth)}
    generic = _split_generic(text)
    if generic:
        name, args = generic
        short = name.split("::")[-1]
        if short == "Option" and args:
            return {"t": "union", "of": [_rust_node(args[0], structs, depth), {"t": "null"}]}
        if short in ("Vec", "VecDeque", "HashSet", "BTreeSet", "LinkedList") and args:
            return {"t": "array", "of": _rust_node(args[0], structs, depth)}
        if short in ("HashMap", "BTreeMap", "IndexMap") and len(args) >= 2:
            key = _rust_node(args[0], structs, depth)
            value = _rust_node(args[1], structs, depth)
            if key.get("t") == "string":
                return {"t": "record", "value": value}
            return {"t": "map", "key": key, "value": value}
        if short == "Result" and args:
            return _rust_node(args[0], structs, depth)
        if short in ("Box", "Arc", "Rc", "Cow", "Pin") and args:
            return _rust_node(args[0], structs, depth)
        if short == "Value" or name.endswith("serde_json::Value"):
            return {"t": "any"}
        return {"t": "unknown"}
    short = text.split("::")[-1]
    if short in ("String", "str", "char"):
        return {"t": "string"}
    if short in ("bool",):
        return {"t": "boolean"}
    if short in (
        "i8", "i16", "i32", "i64", "i128", "isize",
        "u8", "u16", "u32", "u64", "u128", "usize",
        "f32", "f64",
    ):
        return {"t": "number"}
    if short in ("Value",):
        return {"t": "any"}
    if short in ("Duration", "SystemTime", "Instant"):
        return {"t": "unknown"}
    if short in structs and depth < 4:
        return {
            "t": "object",
            "props": [
                {
                    "name": prop["name"],
                    "type": _clone_node(prop["type"], structs, depth + 1)
                    if isinstance(prop["type"], dict)
                    else _rust_node(prop["type"], structs, depth + 1),
                    "optional": False,
                }
                for prop in structs[short].get("props", [])
            ],
        }
    return {"t": "unknown"}


def _clone_node(node: dict[str, Any], structs: dict[str, dict[str, Any]], depth: int) -> dict[str, Any]:
    kind = node.get("t")
    if kind == "array":
        return {"t": "array", "of": _clone_node(node.get("of", {}), structs, depth)}
    if kind == "record":
        return {"t": "record", "value": _clone_node(node.get("value", {}), structs, depth)}
    if kind == "union":
        return {"t": "union", "of": [_clone_node(x, structs, depth) for x in node.get("of", [])]}
    if kind == "object":
        return {
            "t": "object",
            "props": [
                {"name": p["name"], "type": _clone_node(p["type"], structs, depth), "optional": p.get("optional", False)}
                for p in node.get("props", [])
            ],
        }
    if kind == "tuple":
        return {"t": "tuple", "of": [_clone_node(x, structs, depth) for x in node.get("of", [])]}
    return node


def _split_generic(text: str) -> tuple[str, list[str]] | None:
    lt = text.find("<")
    if lt <= 0 or not text.endswith(">"):
        return None
    depth = 0
    for i, ch in enumerate(text[lt:], start=lt):
        if ch == "<":
            depth += 1
        elif ch == ">":
            depth -= 1
            if depth == 0 and i != len(text) - 1:
                return None
    return text[:lt].strip(), _split_top(text[lt + 1 : -1], ",")


def _split_top(text: str, sep: str) -> list[str]:
    parts: list[str] = []
    depth = 0
    current: list[str] = []
    quote = ""
    i = 0
    while i < len(text):
        ch = text[i]
        if quote:
            current.append(ch)
            if ch == "\\" and i + 1 < len(text):
                current.append(text[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = ""
            i += 1
            continue
        if ch in ('"', "'"):
            quote = ch
            current.append(ch)
            i += 1
            continue
        if ch in "<([{":
            depth += 1
        elif ch in ">)]}":
            depth -= 1
        if ch == sep and depth == 0:
            parts.append("".join(current))
            current = []
            i += 1
            continue
        current.append(ch)
        i += 1
    if current:
        parts.append("".join(current))
    return [p.strip() for p in parts if p.strip()]


def _partition_top(text: str, sep: str) -> tuple[str, str, str]:
    depth = 0
    quote = ""
    i = 0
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
        if ch in ('"', "'"):
            quote = ch
            i += 1
            continue
        if ch in "<([{":
            depth += 1
        elif ch in ">)]}":
            depth -= 1
        elif ch == sep and depth == 0:
            return text[:i], sep, text[i + 1 :]
        i += 1
    return text, "", ""


def _last_ident(text: str) -> str | None:
    matches = _IDENT.findall(text)
    return matches[-1] if matches else None


def _match_bracket(text: str, start: int) -> int:
    return _match_pair(text, start, "[", "]")


def _match_paren(text: str, start: int) -> int:
    return _match_pair(text, start, "(", ")")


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
        if ch in ('"', "'"):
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
