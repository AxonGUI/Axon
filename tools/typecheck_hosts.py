#!/usr/bin/env python3
"""对 `hosts/python/axon/` 跑 mypy（与 `axon/` 同一套严格参数）。

Python 运行时分发根就是 `hosts/python/`，宿主适配层在 `axon/hosts/<框架>` 下。
这里把整个 `axon/` 拷进临时目录，避免把 `.venv`/缓存影响类型检查。

用法：uv run python tools/typecheck_hosts.py   （在 hosts/python 的 venv 里跑）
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
        shutil.copytree(HOSTS / "axon", root / "axon")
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
