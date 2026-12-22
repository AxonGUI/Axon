"""CLI 生成工程与 vendor 运行时的打包口径（无 Qt 也能跑）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from axon.cli import _copy_python_core, _write_project_pyproject


REPO = Path(__file__).resolve().parents[3]


class CliPackagingTests(unittest.TestCase):
    def _vendor(self, target: Path) -> Path:
        _copy_python_core(REPO / "hosts" / "python" / "axon", target, "9.9.9")
        return target / "vendor" / "axon-py"

    def test_vendored_runtime_depends_on_extras_not_qt_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pkg = self._vendor(Path(tmp))
            text = (pkg / "pyproject.toml").read_text(encoding="utf-8")
            self.assertIn("dependencies = []", text)
            self.assertIn('qt = ["PySide6>=6.7,<7.0"]', text)
            self.assertIn('webview = ["pywebview>=6.2"]', text)
            self.assertTrue((pkg / "axon" / "hosts" / "pywebview" / "__init__.py").is_file())
            self.assertTrue((pkg / "axon" / "hosts" / "pyside6" / "__init__.py").is_file())

    def test_generated_project_requests_host_extra(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_project_pyproject(root, "app", "pyside6-vue", [], [])
            text = (root / "pyproject.toml").read_text(encoding="utf-8")
            self.assertIn('dependencies = ["axon-gui[qt]"]', text)
            _write_project_pyproject(root, "app2", "pywebview-vue", [], ["pywebview>=6.2"])
            text = (root / "pyproject.toml").read_text(encoding="utf-8")
            self.assertIn('dependencies = ["axon-gui[webview]", "pywebview>=6.2"]', text)


if __name__ == "__main__":
    unittest.main()
