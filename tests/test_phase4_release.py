"""Phase 4 release & packaging tests: version sync, wheel package-data, CLI entry, dependencies."""
from __future__ import annotations

import json
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path

from blade_editor import __version__

ROOT = Path(__file__).resolve().parent.parent


def test_versions_consistent():
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    pkg_json = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
    assert pyproject["project"]["version"] == __version__
    assert pkg_json["version"] == __version__


def test_no_extra_runtime_dependencies():
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    deps = pyproject["project"]["dependencies"]
    names = {d.split(">=")[0].split("<")[0].split("==")[0].strip() for d in deps}
    assert names == {"mcp", "numpy", "pillow", "websockets"}


def test_cli_version_flag():
    proc = subprocess.run(
        [sys.executable, "-m", "blade_editor.server", "--version"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert __version__ in proc.stdout


def test_wheel_contains_required_package_data(tmp_path):
    import importlib.util
    import pytest

    cmd = [sys.executable, "-m", "pip", "wheel", "--no-deps", "-w", str(tmp_path), str(ROOT)]
    if importlib.util.find_spec("setuptools") is not None:
        cmd.insert(4, "--no-build-isolation")
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        if "setuptools" in proc.stderr or "Could not find a version" in proc.stderr or "NewConnectionError" in proc.stderr:
            pytest.skip("wheel build requires setuptools or network access")
        raise AssertionError(f"pip wheel failed:\n{proc.stderr}")
    wheels = list(tmp_path.glob("blade_editor-*.whl"))
    assert len(wheels) == 1
    with zipfile.ZipFile(wheels[0]) as zf:
        names = set(zf.namelist())
    assert "blade_editor/webui.html" in names
    assert "blade_editor/webui.py" in names
    assert "blade_editor/GUIDE.md" in names
    assert "blade_editor/PLAYBOOK.md" in names
    assert "blade_editor/extension_id.txt" in names
    assert any(n.startswith("blade_editor/fonts/") and n.endswith(".ttf") for n in names)
    assert any(n.startswith("blade_editor/motion_templates/") and n.endswith(".tsx") for n in names)
