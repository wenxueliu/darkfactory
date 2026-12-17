from __future__ import annotations

import importlib.util
from pathlib import Path


FRAMEWORK_ROOT = Path(__file__).resolve().parents[1] / "framework"
REPO_ROOT = Path(__file__).resolve().parents[1]


def test_root_installer_only_composes_skills_and_framework(tmp_path: Path) -> None:
    spec = importlib.util.spec_from_file_location(
        "test_root_installer", REPO_ROOT / "install.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)

    wheel = module.build_closed_loop_wheel(tmp_path / "dist", REPO_ROOT)
    assert wheel.is_file()
    framework = module._framework_installer()
    assert framework.__file__ == str(FRAMEWORK_ROOT / "install.py")
    assert not (REPO_ROOT / "closed_loop").exists()
    assert not (REPO_ROOT / "closed_loop_runtime").exists()
    assert not (REPO_ROOT / "document_contracts").exists()
    assert not (REPO_ROOT / "pipeline").exists()


def test_example_skill_bindings_reference_existing_pack_skills() -> None:
    from closed_loop.definitions import load_bindings

    bindings = load_bindings(
        FRAMEWORK_ROOT
        / "examples"
        / "book-reservation"
        / "definitions"
        / "bindings.skills.yaml"
    )
    skills = {path.name for path in (REPO_ROOT / "skills").iterdir() if path.is_dir()}
    assert bindings
    for binding in bindings:
        assert binding.adapter.type == "skill"
        assert binding.adapter.name in skills
