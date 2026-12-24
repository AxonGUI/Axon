"""``axon-gui types`` 的实现：生成 / 校验类型产物。

默认按项目自动生成（不需要带任何参数）：

* Python / Rust / Go 控制器 → ``web/src/axon.generated.ts``
* 前端控制器 → ``controller/js_controllers.py``
* 前端控制器 → ``src-tauri/src/axon_generated.rs``（检测到 ``src-tauri`` 时）
* 前端控制器 → ``host/axon_generated.go``（检测到 ``host/`` 时）

想换位置用 ``--ts-out`` / ``--py-out`` / ``--rust-out`` / ``--go-out``；
只要某一边用 ``--only ts|py|rust|go|both|all``。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from .gogen import render_go
from .go_extract import extract_go
from .rust_extract import extract_rust
from .rustgen import render_rust
from .schema import SchemaError, collect, package_version
from .tsgen import render_typescript

DEFAULT_OUT = Path("web") / "src" / "axon.generated.ts"
DEFAULT_PY_OUT = Path("controller") / "js_controllers.py"
DEFAULT_RUST_OUT = Path("src-tauri") / "src" / "axon_generated.rs"
DEFAULT_GO_OUT = Path("host") / "axon_generated.go"

#: 没给 ``--js`` 时按这些目录找前端源码（先找到先用）
JS_SEARCH_ROOT = ("web/src", "src", "web", "app")
SOURCE_EXT = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs")
SKIP_DIRS = {"node_modules", "dist", ".git", "coverage", ".vitepress", ".angular"}


def _project_root() -> Path:
    """命令可能从 ``web/``（前端工程目录）里跑，这时项目根在上一级。

    判据：当前目录有 ``package.json``，而上一级有 ``controller/``。
    """
    cwd = Path.cwd()
    if (cwd / "package.json").exists():
        markers = ("controller", "src-tauri", "host", "pyproject.toml")
        if any((cwd.parent / m).exists() for m in markers):
            return cwd.parent
    return cwd


def _detect_controllers(root: Path) -> list[str]:
    """没指定模块时，按常见布局猜一个。"""
    for candidate in ("controller", "controllers", "app", "main"):
        if (root / candidate / "__init__.py").exists() or (root / f"{candidate}.py").exists():
            return [candidate]
    return []


def _has_sources(path: Path, *, max_depth: int = 4) -> bool:
    """目录里有没有前端源码（跳过 node_modules / dist 之类）。"""
    base_depth = len(path.parts)
    for child in path.rglob("*"):
        if len(child.parts) - base_depth > max_depth:
            continue
        if any(part in SKIP_DIRS for part in child.parts[base_depth:]):
            continue
        if child.is_file() and child.suffix in SOURCE_EXT:
            return True
    return False


def _detect_js_source(root: Path) -> Path | None:
    """没给 ``--js`` 时自动找一个放前端源码的目录，找不到返回 None。"""
    for candidate in JS_SEARCH_ROOT:
        path = root / candidate
        if path.is_dir() and _has_sources(path):
            return path
    return None


def _detect_rust_source(root: Path) -> Path | None:
    path = root / "src-tauri" / "src"
    if path.is_dir() and any(p.suffix == ".rs" for p in path.rglob("*.rs")):
        return path
    return None


def _detect_go_source(root: Path) -> Path | None:
    path = root / "host"
    if path.is_dir() and any(p.suffix == ".go" for p in path.rglob("*.go")):
        return path
    return None


def _write(path: Path, content: str, *, check: bool) -> bool:
    """写文件；``check`` 模式下只比对。返回 True 表示「已经是期望内容」。"""
    if check:
        if not path.exists():
            print(f"[types] 缺少生成物: {path}（跑一次 `axon-gui types`）", file=sys.stderr)
            return False
        current = path.read_text(encoding="utf-8")
        if current != content:
            print(f"[types] 生成物过期: {path}", file=sys.stderr)
            return False
        return True
    if path.exists() and path.read_text(encoding="utf-8") == content:
        return True
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    print(f"[types] 写入 {path}")
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="axon-gui types",
        description="生成两端类型：Python 控制器 → TS（默认 web/src/axon.generated.ts），"
        "前端控制器 → Python（默认 controller/js_controllers.py）。不带参数就两个都生成。",
    )
    parser.add_argument(
        "--controllers",
        "-c",
        action="append",
        default=None,
        metavar="模块或路径",
        help="导入哪个模块来触发 @AxonController 注册（可重复；省略则猜 controller/ 或 app.py）",
    )
    parser.add_argument(
        "--ts-out",
        "--out",
        "-o",
        dest="out",
        default=None,
        metavar="文件",
        help=f"TypeScript 输出（默认 {DEFAULT_OUT}；--out 是同义别名）",
    )
    parser.add_argument(
        "--js", default=None, metavar="文件或目录", help="前端源码位置（省略则自动找 web/src、src 等）"
    )
    parser.add_argument("--py-out", default=None, metavar="文件", help=f"Python 存根输出（默认 {DEFAULT_PY_OUT}）")
    parser.add_argument(
        "--rust-source", default=None, metavar="文件或目录",
        help="Rust 控制器源码位置（省略则检测 src-tauri/src）",
    )
    parser.add_argument(
        "--go-source", default=None, metavar="文件或目录",
        help="Go 控制器源码位置（省略则检测 host/）",
    )
    parser.add_argument(
        "--rust-out", default=None, metavar="文件",
        help=f"Rust 前端调用客户端输出（默认 {DEFAULT_RUST_OUT}）",
    )
    parser.add_argument(
        "--go-out", default=None, metavar="文件",
        help=f"Go 前端调用客户端输出（默认 {DEFAULT_GO_OUT}）",
    )
    parser.add_argument(
        "--go-package", default="main", metavar="包名",
        help="Go 生成物的 package 名（默认 main）",
    )
    parser.add_argument(
        "--only",
        choices=("auto", "ts", "py", "rust", "go", "both", "all"),
        default="auto",
        help="只生成某一侧（默认 auto：按项目里存在的宿主/前端自动决定；both=ts+py；all=全部）",
    )
    parser.add_argument(
        "--include-internal",
        action="store_true",
        help="连框架内部的转接台控制器一起生成（默认跳过）",
    )
    parser.add_argument("--check", action="store_true", help="只校验生成物是否最新（CI 用），不一致返回 1")
    parser.add_argument("--print", dest="print_only", action="store_true", help="打印到标准输出，不写文件")
    args = parser.parse_args(argv)

    root = _project_root()
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))  # 让 `controller` 这类包能按项目根导入

    rust_source = Path(args.rust_source) if args.rust_source else _detect_rust_source(root)
    go_source = Path(args.go_source) if args.go_source else _detect_go_source(root)
    js_source = Path(args.js) if args.js else _detect_js_source(root)

    modules = args.controllers or _detect_controllers(root)
    want_ts = args.only in ("auto", "ts", "both", "all")
    want_py = args.only in ("py", "both", "all") or (
        args.only == "auto" and (bool(modules) or args.py_out is not None)
    )
    want_rust = args.only in ("rust", "all") or (
        args.only == "auto" and (args.rust_out is not None or rust_source is not None)
    )
    want_go = args.only in ("go", "all") or (
        args.only == "auto" and (args.go_out is not None or go_source is not None)
    )
    ok = True

    # ---- 方向一：控制器 → TS（Python + Rust + Go 合并） ----
    if want_ts:
        controllers: list[dict[str, Any]] = []
        version = ""
        try:
            if modules:
                schema = collect(*modules, include_internal=args.include_internal)
                controllers.extend(schema.get("controllers", []))
                version = schema.get("axonVersion", "")
            if rust_source is not None:
                rust_schema = extract_rust(rust_source)
                controllers.extend(rust_schema.get("controllers", []))
                version = version or rust_schema.get("axonVersion", "")
            if go_source is not None:
                go_schema = extract_go(go_source)
                controllers.extend(go_schema.get("controllers", []))
                version = version or go_schema.get("axonVersion", "")
        except SchemaError as exc:
            print(f"[types] {exc}", file=sys.stderr)
            return 2
        except ModuleNotFoundError as exc:
            print(f"[types] 导入控制器模块失败: {exc}（用 --controllers 指定）", file=sys.stderr)
            return 2

        ids: dict[str, str] = {}
        for c in controllers:
            cid = str(c.get("id", ""))
            if cid in ids:
                print(f"[types] 控制器 ID 冲突: {cid}（{ids[cid]} 与另一来源）", file=sys.stderr)
                return 2
            ids[cid] = str(c.get("source", ""))
        controllers.sort(key=lambda c: str(c.get("id", "")))
        merged = {
            "schemaVersion": 1,
            "axonVersion": version or package_version(),
            "controllers": controllers,
        }
        parts = list(modules)
        if rust_source is not None:
            parts.append(str(rust_source))
        if go_source is not None:
            parts.append(str(go_source))
        source = ", ".join(parts) if parts else "（未指定控制器模块）"
        typescript = render_typescript(merged, source=source)
        if args.print_only:
            print(typescript)
        else:
            out = Path(args.out) if args.out else root / DEFAULT_OUT
            ok = _write(out, typescript, check=args.check) and ok

    # 前端控制器只抽取一次（Python 存根 / Rust 客户端 / Go 客户端共用）
    js_controllers: list[dict[str, Any]] | None = None
    if want_py or want_rust or want_go:
        if js_source is not None:
            from .extract import extract_javascript

            try:
                js_controllers = extract_javascript(js_source)
            except SchemaError as exc:
                print(f"[types] {exc}", file=sys.stderr)
                return 2
        else:
            explicit = args.only in ("py", "rust", "go", "both", "all")
            hint = "用 --js 指定；或只想生成 TS 就加 --only ts"
            if explicit:
                print(f"[types] 没找到前端源码（{hint}）", file=sys.stderr)
                if args.check or args.only in ("rust", "go"):
                    return 1 if args.check else 2
            else:
                print(f"[types] 没找到前端源码（{hint}），跳过前端控制器生成", file=sys.stderr)

    # ---- 方向二：TS → Python ----
    if want_py and js_controllers is not None:
        from .pygen import render_python

        python = render_python(js_controllers, source=str(js_source))
        if args.print_only:
            print(python)
        else:
            py_out = Path(args.py_out) if args.py_out else root / DEFAULT_PY_OUT
            ok = _write(py_out, python, check=args.check) and ok

    # ---- 方向三：TS → Rust ----
    if want_rust and js_controllers is not None:
        rust = render_rust(js_controllers, source=str(js_source))
        if args.print_only:
            print(rust)
        else:
            rust_out = Path(args.rust_out) if args.rust_out else root / DEFAULT_RUST_OUT
            ok = _write(rust_out, rust, check=args.check) and ok

    # ---- 方向四：TS → Go ----
    if want_go and js_controllers is not None:
        go = render_go(js_controllers, source=str(js_source), package=args.go_package)
        if args.print_only:
            print(go)
        else:
            go_out = Path(args.go_out) if args.go_out else root / DEFAULT_GO_OUT
            ok = _write(go_out, go, check=args.check) and ok

    if args.check and not ok:
        print("[types] 类型产物与源码不一致：跑一次 `axon-gui types` 并把产物一起提交", file=sys.stderr)
        return 1
    return 0
