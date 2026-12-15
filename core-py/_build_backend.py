"""Keep checkout installs editable and source distributions self-contained."""

import json
import sys
from pathlib import Path
from shutil import copytree, ignore_patterns
from subprocess import run
from tempfile import TemporaryDirectory

from setuptools.build_meta import (
    build_editable,
    build_wheel,
    get_requires_for_build_editable,
    get_requires_for_build_sdist,
    get_requires_for_build_wheel,
    prepare_metadata_for_build_editable,
    prepare_metadata_for_build_wheel,
)


def build_sdist(sdist_directory, config_settings=None):
    """Stage the install layout before setuptools collects archive members."""
    source = Path(__file__).resolve().parent
    output = Path(sdist_directory).resolve()
    with TemporaryDirectory() as temp:
        project = Path(temp)
        ignore = ignore_patterns("__pycache__", "*.pyc")
        copytree(source / "axon", project / "axon", ignore=ignore)
        copytree(source.parent / "hosts" / "python", project / "axon" / "hosts", ignore=ignore)
        (project / "README.md").write_bytes((source / "README.md").read_bytes())
        config = (source / "pyproject.toml").read_text(encoding="utf-8")
        config = config.replace('build-backend = "_build_backend"\nbackend-path = ["."]',
                                'build-backend = "setuptools.build_meta"')
        config = config.replace('"../hosts/python', '"axon/hosts')
        (project / "pyproject.toml").write_text(config, encoding="utf-8")
        result = run(
            [sys.executable, "-c",
             "import json, sys; from setuptools import build_meta; "
             "print(build_meta.build_sdist(sys.argv[1], json.loads(sys.argv[2])))",
             str(output), json.dumps(config_settings)],
            cwd=project, check=True, capture_output=True, text=True,
        )
        return result.stdout.splitlines()[-1]
