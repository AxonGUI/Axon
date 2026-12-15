#!/usr/bin/env python3
"""对 `hosts/python/<框架>/` 跑 mypy（与 `axon/` 同一套严格参数）。

宿主适配层的源码在仓库根的 `hosts/python/`（与 `hosts/rust/` 并列），但它的公开
导入路径是 `axon.hosts.<框架>`（wheel 里靠 core-py/pyproject.toml 的 package-dir
映射）。mypy 没有 package-dir 概念，所以这里把 `axon/` 与两个宿主目录拼进一个
临时树，按真实模块路径检查。

用法：uv run python tools/typecheck_hosts.py   （在 core-py 的 venv 里跑）
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HOSTS = REPO / "hosts" / "python"


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        shutil.copytree(REPO / "core-py" / "axon", root / "axon")
        for frame in ("pyside6", "pywebview"):
            shutil.copytree(HOSTS / frame, root / "axon" / "hosts" / frame)
        return subprocess.call(
            [
                sys.executable,
                "-m",
                "mypy",
                "--strict",
                "--ignore-missing-imports",
                "--python-version",
                "3.12",
                "axon",
            ],
            cwd=root,
        )


if __name__ == "__main__":
    raise SystemExit(main())
