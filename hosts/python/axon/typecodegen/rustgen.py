"""把前端控制器渲染成 Rust 强类型调用客户端（调用 JS 控制器）。

生成物使用 ``axon_controller::js`` 的 ``call/get/set``（宿主里已经有 JS 桥），
所以只依赖 ``serde_json`` 与 ``axon-controller``，不额外引依赖。
"""

from __future__ import annotations

import re
from typing import Any

from .tsnode import is_nullable, parse_type

_RUST_RESERVED = {
    "as", "break", "const", "continue", "crate", "else", "enum", "extern", "false",
    "fn", "for", "if", "impl", "in", "let", "loop", "match", "mod", "move", "mut",
    "pub", "ref", "return", "self", "Self", "static", "struct", "super", "trait",
    "true", "type", "unsafe", "use", "where", "while", "async", "await", "dyn",
    "abstract", "become", "box", "do", "final", "macro", "override", "priv",
    "typeof", "unsized", "virtual", "yield", "try",
}


def render_rust(controllers: list[dict[str, Any]], *, source: str = "") -> str:
    lines = [
        "//! 由 `axon-gui types` 生成，请勿手改。",
        "//!",
        "//! 调用前端控制器：`let api = axon_generated::connect(); api.docs_js().mirror(...)?;`",
        "#![allow(dead_code, unused_imports, clippy::all)]",
        "",
        "use serde_json::json;",
        "",
        "/// 前端调用默认超时（毫秒）。",
        "pub const DEFAULT_TIMEOUT_MS: u64 = 10_000;",
        "",
        "#[derive(Debug, Clone, Default)]",
        "pub struct AxonJsApi;",
        "",
        "impl AxonJsApi {",
        "    pub fn new() -> Self {",
        "        Self",
        "    }",
    ]
    if not controllers:
        lines.append("    // 没有在前端源码里找到 AxonController.register(...)")
    for controller in controllers:
        cid = str(controller.get("name", ""))
        cname = _type_name(cid)
        lines.append(f"    pub fn {_snake(cid)}(&self) -> {cname} {{")
        lines.append(f"        {cname}")
        lines.append("    }")
    lines.extend(["}", "", "pub fn connect() -> AxonJsApi {", "    AxonJsApi", "}", ""])

    for controller in controllers:
        lines.extend(_render_controller(controller))
        lines.append("")
    return "\n".join(lines)


def _render_controller(controller: dict[str, Any]) -> list[str]:
    cid = str(controller.get("name", ""))
    cname = _type_name(cid)
    out = [
        "#[derive(Debug, Clone, Default)]",
        f"pub struct {cname};",
        "",
        f"impl {cname} {{",
    ]
    members = controller.get("members") or []
    for member in members:
        if member.get("kind") == "prop":
            out.extend(_render_prop(cid, member))
        else:
            out.extend(_render_method(cid, member))
    if not members:
        out.append("    // 没有成员")
    out.append("}")
    return out


def _render_prop(cid: str, prop: dict[str, Any]) -> list[str]:
    name = str(prop.get("name", ""))
    fname = _snake(name)
    node = parse_type(prop.get("type"))
    optional = bool(prop.get("optional"))
    rtype = _rust_type(node, optional=optional)
    if node.get("t") == "null":
        rtype = "()"
    out = [
        f"    /// 属性 `{name}`。",
        f"    pub fn {fname}(&self) -> Result<{rtype}, String> {{",
        f"        let value = axon_controller::js::get({_lit(cid)}, {_lit(name)}, DEFAULT_TIMEOUT_MS)?;",
        _decode_line(rtype, f"{cid}.{name}"),
        "    }",
    ]
    setter_name = "set_" + fname
    if setter_name == fname:
        setter_name = fname + "_set"
    param_type = _rust_type(node, optional=optional)
    if node.get("t") == "null":
        param_type = "serde_json::Value"
    out.extend(
        [
            f"    /// 写属性 `{name}`。",
            f"    pub fn {setter_name}(&self, value: {param_type}) -> Result<(), String> {{",
            f"        axon_controller::js::set({_lit(cid)}, {_lit(name)}, json!(value), DEFAULT_TIMEOUT_MS)?;",
            "        Ok(())",
            "    }",
        ]
    )
    return out


def _render_method(cid: str, member: dict[str, Any]) -> list[str]:
    name = str(member.get("name", ""))
    fname = _snake(name)
    params = member.get("params") or []
    rendered_params: list[str] = []
    arg_pushes: list[str] = []
    for param in params:
        pname = _safe_ident(_snake(str(param.get("name", "arg"))))
        node = parse_type(param.get("type"))
        ptype = _rust_type(node, optional=bool(param.get("optional")))
        if param.get("variadic"):
            ptype = f"Vec<{_rust_type(node)}>"
            rendered_params.append(f"{pname}: {ptype}")
            arg_pushes.append(f"        args.extend({pname}.into_iter().map(|v| json!(v)));")
        else:
            rendered_params.append(f"{pname}: {ptype}")
            arg_pushes.append(f"        args.push(json!({pname}));")
    ret_node = parse_type(member.get("ret"))
    ret_type = _rust_type(ret_node)
    if ret_node.get("t") == "null":
        ret_type = "()"
    out = [
        f"    /// 调用前端方法 `{name}`。",
        f"    pub fn {fname}(&self{''.join(', ' + p for p in rendered_params)}) -> Result<{ret_type}, String> {{",
        "        let mut args: Vec<serde_json::Value> = Vec::new();",
        *arg_pushes,
        f"        let value = axon_controller::js::call({_lit(cid)}, {_lit(name)}, args, DEFAULT_TIMEOUT_MS)?;",
    ]
    if ret_type == "()":
        out.append("        Ok(())")
    elif ret_node.get("t") in ("any", "unknown", "object"):
        out.append("        Ok(value)")
    else:
        out.append(
            f"        serde_json::from_value::<{ret_type}>(value).map_err(|e| format!(\"{cid}.{name}: {{e}}\"))"
        )
    out.append("    }")
    return out


def _decode_line(rtype: str, path: str) -> str:
    if rtype == "()":
        return "        Ok(())"
    if rtype in ("serde_json::Value",):
        return "        Ok(value)"
    safe = path.replace("\\", "\\\\").replace('"', '\\"')
    return f'        serde_json::from_value::<{rtype}>(value).map_err(|e| format!("{safe}: {{e}}"))'


def _rust_type(node: dict[str, Any], *, optional: bool = False) -> str:
    nullable, inner = is_nullable(node)
    base = _rust_type_inner(inner)
    if nullable or optional:
        return f"Option<{base}>"
    return base


def _rust_type_inner(node: dict[str, Any]) -> str:
    kind = node.get("t")
    if kind == "number":
        return "f64"
    if kind == "string":
        return "String"
    if kind == "boolean":
        return "bool"
    if kind == "null":
        return "()"
    if kind in ("any", "unknown", "object"):
        return "serde_json::Value"
    if kind == "literal":
        value = node.get("value")
        if isinstance(value, bool):
            return "bool"
        if isinstance(value, (int, float)):
            return "f64"
        return "String"
    if kind == "array":
        return f"Vec<{_rust_type(node.get('of', {'t': 'unknown'}))}>"
    if kind == "tuple":
        items = [_rust_type(x) for x in node.get("of", [])]
        return "(" + ", ".join(items) + ("," if len(items) == 1 else "") + ")"
    if kind == "record":
        return f"std::collections::HashMap<String, {_rust_type(node.get('value', {'t': 'unknown'}))}>"
    if kind == "map":
        return f"std::collections::HashMap<String, {_rust_type(node.get('value', {'t': 'unknown'}))}>"
    if kind == "union":
        return "serde_json::Value"
    return "serde_json::Value"


def _snake(name: str) -> str:
    text = re.sub(r"[^A-Za-z0-9_]", "_", name)
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", text)
    text = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", text)
    text = re.sub(r"_+", "_", text).strip("_").lower()
    if not text:
        text = "value"
    if text[0].isdigit():
        text = "_" + text
    return _safe_ident(text)


def _type_name(name: str) -> str:
    raw = re.sub(r"[^A-Za-z0-9_]", "_", name)
    if not raw:
        raw = "Controller"
    if raw[0].isdigit():
        raw = "C" + raw
    if not raw[0].isupper():
        raw = raw[0].upper() + raw[1:]
    if raw in _RUST_RESERVED:
        raw += "_"
    return raw


def _safe_ident(name: str) -> str:
    if name in _RUST_RESERVED:
        return name + "_"
    return name


def _lit(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
