from __future__ import annotations

import argparse
import importlib.util
import tomllib
from pathlib import Path

import pytest


FRAMEWORK_ROOT = Path(__file__).resolve().parents[1]


def _load_framework_installer():
    spec = importlib.util.spec_from_file_location(
        "test_framework_installer", FRAMEWORK_ROOT / "install.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_framework_packages_have_independent_projects() -> None:
    expected = {
        "kernel": ("harness-closed-loop", "closed_loop"),
        "runtime": ("harness-closed-loop-runtime", "closed_loop_runtime"),
        "contracts": ("harness-document-contracts", "document_contracts"),
    }
    for directory, (distribution, package) in expected.items():
        project = FRAMEWORK_ROOT / directory / "pyproject.toml"
        assert project.is_file()
        metadata = tomllib.loads(project.read_text(encoding="utf-8"))
        assert metadata["project"]["name"] == distribution
        assert (FRAMEWORK_ROOT / directory / package / "__init__.py").is_file()


def test_framework_installer_copies_control_plane_without_skill_pack(tmp_path: Path) -> None:
    installer = _load_framework_installer()
    args = argparse.Namespace(user=False, target=tmp_path)
    installer.install_pipeline(args, dry_run=False)

    assert (tmp_path / "pipeline" / "flows" / "01-design.yaml").is_file()
    assert (tmp_path / "pipeline" / "adapters" / "dsh.py").is_file()
    assert not (tmp_path / "skills").exists()


@pytest.mark.parametrize(
    "relative",
    ["README.md", "install.py", "pipeline/README.md", "tests/test_closed_loop_boundary.py"],
)
def test_framework_stays_self_contained(relative: str) -> None:
    assert (FRAMEWORK_ROOT / relative).is_file()
