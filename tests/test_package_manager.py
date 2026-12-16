from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tarfile
import time
import venv
import zipfile
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("harness_package", ROOT / "package.py")
assert SPEC is not None and SPEC.loader is not None
package = importlib.util.module_from_spec(SPEC)
sys.modules["harness_package"] = package
SPEC.loader.exec_module(package)

INSTALL_SPEC = importlib.util.spec_from_file_location(
    "harness_install", ROOT / "install.py"
)
assert INSTALL_SPEC is not None and INSTALL_SPEC.loader is not None
install_module = importlib.util.module_from_spec(INSTALL_SPEC)
sys.modules["harness_install"] = install_module
INSTALL_SPEC.loader.exec_module(install_module)


def _venv_python(tmp_path: Path) -> Path:
    env_dir = tmp_path / "venv"
    try:
        venv.EnvBuilder(with_pip=True, system_site_packages=True).create(env_dir)
    except Exception as exc:  # pragma: no cover - environment dependent
        pytest.skip(f"venv with pip is unavailable: {exc}")
    python = env_dir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.is_file():  # pragma: no cover - environment dependent
        pytest.skip("venv did not create a python executable")
    return python


def test_build_package_contains_manifest_and_payload(tmp_path: Path) -> None:
    artifact = package.build_package(ROOT, tmp_path / "dist", version="9.9.9")

    manifest = package.read_manifest(artifact)
    assert manifest["name"] == "harness-multiagents"
    assert manifest["version"] == "9.9.9"
    assert any(item["path"] == "skills/sw-setup/SKILL.md" for item in manifest["payload"])

    with tarfile.open(artifact, "r:gz") as archive:
        names = set(archive.getnames())
    assert "harness-package.json" in names
    assert "package.py" in names
    assert "framework/kernel/closed_loop/changes.py" in names
    assert "framework/contracts/document_contracts/__init__.py" in names
    assert "framework/contracts/document_contracts/__main__.py" in names
    assert "framework/kernel/closed_loop/__init__.py" in names
    assert "framework/kernel/closed_loop/traceability.py" in names
    assert "framework/kernel/closed_loop/issues.py" in names
    assert "framework/kernel/closed_loop/builtin/rules/design.yaml" in names
    assert "framework/kernel/closed_loop/builtin/checks.yaml" in names
    assert "framework/runtime/closed_loop_runtime/__init__.py" in names
    assert "framework/runtime/closed_loop_runtime/scheduler.py" in names
    assert "framework/kernel/pyproject.toml" in names
    assert "scripts/interactive-init.py" in names
    assert "skills/sw-setup/SKILL.md" in names
    assert "framework/kernel/closed_loop/control.py" in names
    assert "framework/pipeline/flows/01-design.yaml" in names
    assert "framework/pipeline/adapters/dsh.py" in names
    assert "framework/install.py" in names
    assert ".claude/settings.local.json" not in names


def test_local_publish_and_download_use_repository_index(tmp_path: Path) -> None:
    artifact = package.build_package(ROOT, tmp_path / "dist", version="1.2.3")
    repository = tmp_path / "repository"

    result = package.publish_local(artifact, repository)
    assert result["version"] == "1.2.3"
    index = json.loads((repository / "packages" / "index.json").read_text())
    assert index["latest"] == "1.2.3"

    downloaded = package.download_package(repository, tmp_path / "downloads")
    assert downloaded.name == artifact.name
    assert downloaded.read_bytes() == artifact.read_bytes()


def test_document_contracts_wheel_is_pure_python(tmp_path: Path) -> None:
    wheel = install_module.build_document_contracts_wheel(tmp_path / "dist", ROOT)

    assert wheel.name == "harness_document_contracts-1.0.0-py3-none-any.whl"
    with zipfile.ZipFile(wheel) as archive:
        names = set(archive.namelist())
    assert "document_contracts/__init__.py" in names
    assert "document_contracts/__main__.py" in names
    assert "harness_document_contracts-1.0.0.dist-info/METADATA" in names
    assert "harness_document_contracts-1.0.0.dist-info/RECORD" in names
    assert not any("__pycache__" in name for name in names)


def test_closed_loop_wheel_is_pure_python(tmp_path: Path) -> None:
    wheel = install_module.build_closed_loop_wheel(tmp_path / "dist", ROOT)

    assert wheel.name == "harness_closed_loop-0.1.0-py3-none-any.whl"
    with zipfile.ZipFile(wheel) as archive:
        names = set(archive.namelist())
    assert "closed_loop/__init__.py" in names
    assert "closed_loop/cli.py" in names
    assert "closed_loop/traceability.py" in names
    assert "closed_loop/issues.py" in names
    assert "closed_loop/builtin/rules/design.yaml" in names
    assert "closed_loop/builtin/checks.yaml" in names
    assert "harness_closed_loop-0.1.0.dist-info/METADATA" in names
    assert "harness_closed_loop-0.1.0.dist-info/RECORD" in names
    assert not any("__pycache__" in name for name in names)


def test_closed_loop_runtime_wheel_is_pure_python(tmp_path: Path) -> None:
    wheel = install_module.build_closed_loop_runtime_wheel(tmp_path / "dist", ROOT)

    assert wheel.name == "harness_closed_loop_runtime-0.1.0-py3-none-any.whl"
    with zipfile.ZipFile(wheel) as archive:
        names = set(archive.namelist())
    assert "closed_loop_runtime/__init__.py" in names
    assert "closed_loop_runtime/cli.py" in names
    assert "closed_loop_runtime/scheduler.py" in names
    assert "closed_loop_runtime/engines.py" in names
    assert "harness_closed_loop_runtime-0.1.0.dist-info/METADATA" in names
    assert not any("__pycache__" in name for name in names)


def test_install_downloaded_package_to_project(tmp_path: Path) -> None:
    artifact = package.build_package(ROOT, tmp_path / "dist", version="1.2.4")
    target = tmp_path / "project"
    target.mkdir()
    python = _venv_python(tmp_path)

    package.install_package(
        artifact,
        target,
        platforms=("codex",),
        force=True,
        python_executable=str(python),
    )

    assert (target / ".agents" / "skills" / "sw-setup" / "SKILL.md").is_file()
    assert (target / ".codex" / "hooks.json").is_file()
    # The machine layer is a pip package, never a folder in the workspace.
    assert not (target / "document_contracts").exists()
    assert not (target / ".codex" / "document_contracts").exists()

    result = subprocess.run(
        [str(python), "-m", "document_contracts", "--help"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    result = subprocess.run(
        [str(python), "-m", "closed_loop", "--help"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    result = subprocess.run(
        [str(python), "-m", "closed_loop_runtime", "--help"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def _fake_graph_wiki(tmp_path: Path, body: str) -> Path:
    bindir = tmp_path / "fake-bin"
    bindir.mkdir(exist_ok=True)
    script = bindir / "graph-wiki"
    script.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    script.chmod(0o755)
    return bindir


@pytest.mark.skipif(os.name == "nt", reason="POSIX shell fake")
def test_init_creates_knowledge_base_with_graph_wiki(tmp_path: Path, monkeypatch) -> None:
    bindir = _fake_graph_wiki(
        tmp_path,
        'case "$1" in --version) echo "graph-wiki 9.9.9"; exit 0;; esac\n'
        'vault=""\n'
        'while [ $# -gt 0 ]; do\n'
        '  case "$1" in --vault) vault="$2"; shift 2;; *) shift;; esac\n'
        'done\n'
        'mkdir -p "$vault/_meta/context"\n'
        ': > "$vault/.manifest.json"\n',
    )
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    target = tmp_path / "workspace"

    assert package.main(["init", "--target", str(target), "--no-install"]) == 0

    assert (target / "knowledge" / "base" / ".manifest.json").is_file()
    assert (target / "knowledge" / "base" / "_meta" / "context").is_dir()


@pytest.mark.skipif(os.name == "nt", reason="POSIX shell fake")
def test_knowledge_base_installs_graph_wiki_when_missing(tmp_path: Path, monkeypatch) -> None:
    bindir = _fake_graph_wiki(
        tmp_path,
        'case "$1" in --version) exit 0;; esac\n'
        'vault=""\n'
        'while [ $# -gt 0 ]; do\n'
        '  case "$1" in --vault) vault="$2"; shift 2;; *) shift;; esac\n'
        'done\n'
        'mkdir -p "$vault/_meta/context"\n'
        ': > "$vault/.manifest.json"\n',
    )
    script = bindir / "graph-wiki"
    state = {"installed": False}

    def fake_invocation(python_executable: str) -> list[str] | None:
        return [str(script)] if state["installed"] else None

    def fake_install(python_executable: str, *, break_system_packages: bool = False) -> None:
        state["installed"] = True

    monkeypatch.setattr(package, "graph_wiki_invocation", fake_invocation)
    monkeypatch.setattr(package, "install_graph_wiki", fake_install)
    target = tmp_path / "workspace"
    target.mkdir()

    result = package.ensure_knowledge_base(target)

    assert state["installed"] is True
    assert result["status"] == "READY"
    assert result["installed"] is True
    assert (target / "knowledge" / "base" / ".manifest.json").is_file()


def test_init_reuses_an_existing_vault(tmp_path: Path, monkeypatch) -> None:
    bindir = _fake_graph_wiki(
        tmp_path,
        'case "$1" in --version) exit 0;; esac\n'
        'vault=""\n'
        'while [ $# -gt 0 ]; do\n'
        '  case "$1" in --vault) vault="$2"; shift 2;; *) shift;; esac\n'
        'done\n'
        ': > "$vault/setup-ran"\n',
    )
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    target = tmp_path / "workspace"
    vault = target / "knowledge" / "base"
    vault.mkdir(parents=True)
    (vault / ".manifest.json").write_text("{}", encoding="utf-8")

    result = package.ensure_knowledge_base(target)

    assert result["status"] == "READY"
    assert result["action"] == "reused"
    assert not (vault / "setup-ran").exists()


@pytest.mark.skipif(os.name == "nt", reason="POSIX shell fake")
def test_knowledge_base_repairs_a_partial_vault(tmp_path: Path, monkeypatch) -> None:
    bindir = _fake_graph_wiki(
        tmp_path,
        'case "$1" in --version) exit 0;; esac\n'
        'vault=""; force=0\n'
        'while [ $# -gt 0 ]; do\n'
        '  case "$1" in --vault) vault="$2"; shift 2;; --force) force=1; shift;; *) shift;; esac\n'
        'done\n'
        '[ "$force" = "1" ] || { echo "refusing without --force" >&2; exit 1; }\n'
        'mkdir -p "$vault/_meta/context"\n'
        ': > "$vault/.manifest.json"\n',
    )
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    target = tmp_path / "workspace"
    vault = target / "knowledge" / "base"
    (vault / "_meta").mkdir(parents=True)

    result = package.ensure_knowledge_base(target)

    assert result["action"] == "repaired"
    assert (vault / ".manifest.json").is_file()


def test_knowledge_base_refuses_a_non_vault_directory(tmp_path: Path) -> None:
    target = tmp_path / "workspace"
    vault = target / "knowledge" / "base"
    vault.mkdir(parents=True)
    (vault / "notes.md").write_text("user data", encoding="utf-8")

    with pytest.raises(package.PackageError, match="not a graph-wiki vault"):
        package.ensure_knowledge_base(target)


def test_knowledge_base_reports_setup_failure(tmp_path: Path, monkeypatch) -> None:
    bindir = _fake_graph_wiki(
        tmp_path,
        'case "$1" in --version) exit 0;; esac\necho "boom" >&2\nexit 1\n',
    )
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    target = tmp_path / "workspace"
    target.mkdir()

    with pytest.raises(package.PackageError, match="graph-wiki setup failed"):
        package.ensure_knowledge_base(target)


def test_init_can_skip_the_knowledge_base(tmp_path: Path) -> None:
    target = tmp_path / "workspace"

    assert (
        package.main(
            ["init", "--target", str(target), "--no-install", "--no-knowledge-base"]
        )
        == 0
    )

    assert not (target / "knowledge" / "base").exists()


def test_install_accepts_a_source_checkout(tmp_path: Path) -> None:
    target = tmp_path / "project"
    target.mkdir()

    result = package.install_package(
        ROOT,
        target,
        platforms=("dsh",),
        dry_run=True,
        python_executable=sys.executable,
    )

    assert result["status"] == "READY"
    assert result["package"] == "harness-multiagents"
    assert result["version"] == package.DEFAULT_VERSION
    assert result["platforms"] == ["dsh"]


def test_install_dsh_platform_reuses_the_agents_root(tmp_path: Path) -> None:
    artifact = package.build_package(ROOT, tmp_path / "dist", version="1.2.5")
    target = tmp_path / "project"
    target.mkdir()
    python = _venv_python(tmp_path)

    package.install_package(
        artifact,
        target,
        platforms=("dsh",),
        force=True,
        python_executable=str(python),
    )

    # DSH reads the Codex skill root; there is no separate .dsh/skills install.
    assert (target / ".agents" / "skills" / "sw-setup" / "SKILL.md").is_file()
    assert (target / ".agents" / "skills" / "sw-controller" / "SKILL.md").is_file()
    assert not (target / ".agents" / "skills" / "sw-brainstorming").exists()
    assert not (target / ".agents" / "skills" / "sw-traceability" / "scripts" / "trace.py").exists()
    assert not (target / ".agents" / "skills" / "sw-issue-manager" / "scripts" / "issue.py").exists()
    assert not (target / "change.py").exists()
    assert not (target / "pipeline" / "pipeline.py").exists()
    assert (target / "pipeline" / "flows" / "06-change.yaml").is_file()
    assert not (target / ".dsh").exists()
    # DSH has no hook file and no Markdown agent-file convention.
    assert not (target / ".claude").exists()
    assert not (target / ".codex").exists()

    record = json.loads((target / ".harness" / "installation.json").read_text())
    assert record["platforms"] == ["dsh"]
    assert "sw-setup" in record["adapters"]
    assert "sw-tdd-agent" in record["adapters"]
    assert "sw-brainstorming" not in record["adapters"]


def test_init_preserves_an_existing_knowledge_readme(tmp_path: Path) -> None:
    target = tmp_path / "workspace"
    (target / "knowledge").mkdir(parents=True)
    readme = target / "knowledge" / "README.md"
    readme.write_text("# project-specific boundary notes\n", encoding="utf-8")

    package.initialize_workspace(target)

    assert readme.read_text(encoding="utf-8") == "# project-specific boundary notes\n"


def test_init_honors_custom_worktree_base(tmp_path: Path) -> None:
    target = tmp_path / "workspace"

    package.initialize_workspace(target, worktree_base="custom-wt")

    assert (target / "custom-wt").is_dir()
    assert "custom-wt/" in (target / ".gitignore").read_text().splitlines()
    assert not (target / ".worktree").exists()


def test_installation_record_is_byte_stable_for_identical_runs(tmp_path: Path) -> None:
    target = tmp_path / "workspace"
    target.mkdir()
    manifest = {"name": "harness-multiagents", "version": "9.9.9"}
    record = target / ".harness" / "installation.json"

    package._record_installation(target, manifest, ("codex", "dsh"), "project")
    first = record.read_bytes()

    time.sleep(0.02)
    # Same set in a different order is the same installation.
    package._record_installation(target, manifest, ("dsh", "codex"), "project")
    assert record.read_bytes() == first

    time.sleep(0.02)
    package._record_installation(target, manifest, ("claude",), "project")
    updated = json.loads(record.read_text())
    assert updated["platforms"] == ["claude"]
    assert updated["installed_at"] != json.loads(first)["installed_at"]


def test_initialize_workspace_is_idempotent_and_writes_agent_config(tmp_path: Path) -> None:
    target = tmp_path / "workspace"

    first = package.initialize_workspace(
        target,
        business_domain="internal-tools",
        communication_language="Chinese",
        user_name="Alice",
        enabled_reviewers="logic",
    )
    second = package.initialize_workspace(
        target,
        business_domain="internal-tools",
        communication_language="Chinese",
        user_name="Alice",
        enabled_reviewers="logic",
    )

    assert first["created"]
    assert second["created"] == []
    assert (target / "services").is_dir()
    assert (target / "knowledge" / "requirements").is_dir()
    assert (target / "knowledge" / "value-assessment").is_dir()
    assert (target / "knowledge" / "index.md").is_file()
    layers = (target / "knowledge" / "README.md").read_text(encoding="utf-8")
    assert "two layers" in layers
    assert "base/" in layers
    config = (target / "_context" / "config.yaml").read_text()
    assert 'business_domain: "internal-tools"' in config
    assert 'enabled_reviewers: "logic"' in config
    assert not (target / "_context" / "workspace.yaml").exists()
    assert "sw.workspace.paths" not in config


def _installer_args(tmp_path: Path, **values: object) -> object:
    import argparse

    defaults = {
        "user": False,
        "target": tmp_path,
        "claude": True,
        "codex": False,
        "dsh": False,
        "minimal": False,
        "all_skills": False,
        "adapters": None,
        "dry_run": False,
        "force": True,
    }
    defaults.update(values)
    return argparse.Namespace(**defaults)


def test_default_skill_selection_is_bound_adapters_and_bootstrap() -> None:
    required = install_module._required_skill_adapters()
    selected = install_module.get_skill_list(_installer_args(Path(".")))
    all_skills = {
        path.name for path in (ROOT / "skills").iterdir()
        if path.is_dir() and path.name != "reports"
    }

    assert required
    assert required <= set(selected)
    assert install_module.BOOTSTRAP_SKILLS <= set(selected)
    assert "sw-setup" in selected
    assert "sw-tdd-agent" in selected
    assert "sw-brainstorming" not in selected
    assert len(selected) < len(all_skills)


def test_explicit_adapter_selection_and_all_skills_override_defaults(tmp_path: Path) -> None:
    selected = install_module.get_skill_list(
        _installer_args(tmp_path, adapters=["sw-tdd-agent,sw-reviewer-logic"])
    )
    assert selected == ["sw-reviewer-logic", "sw-tdd-agent"]

    everything = install_module.get_skill_list(
        _installer_args(tmp_path, all_skills=True)
    )
    assert "sw-brainstorming" in everything
    assert len(everything) == len([
        path for path in (ROOT / "skills").iterdir()
        if path.is_dir() and path.name != "reports"
    ])

    with pytest.raises(SystemExit):
        install_module.get_skill_list(
            _installer_args(tmp_path, adapters=["missing-adapter"])
        )


def test_selected_adapters_copy_their_agents_and_not_unselected_skills(tmp_path: Path) -> None:
    args = _installer_args(tmp_path, adapters=["sw-tdd-agent"])
    roots = install_module.get_platform_roots(args)
    skills = install_module.get_skill_list(args)

    install_module.install_skills(args, skills, roots, dry_run=False)
    install_module.install_agent_templates(args, roots, dry_run=False, skill_list=skills)

    installed = tmp_path / ".claude" / "skills"
    assert (installed / "sw-tdd-agent" / "SKILL.md").is_file()
    assert not (installed / "sw-controller").exists()
    assert (tmp_path / ".claude" / "agents" / "sw-tdd-agent.md").is_file()
    assert not (tmp_path / ".claude" / "agents" / "sw-controller-agent.md").exists()


def test_install_pipeline_removes_legacy_control_plane_scripts(tmp_path: Path) -> None:
    legacy = tmp_path / "pipeline"
    (legacy / "adapters").mkdir(parents=True)
    (legacy / "dsh-templates").mkdir(parents=True)
    (legacy / "pipeline.py").write_text("legacy", encoding="utf-8")
    (legacy / "adapters" / "export_dsh_templates.py").write_text("legacy", encoding="utf-8")
    (legacy / "dsh-templates" / "sw-design.json").write_text("legacy", encoding="utf-8")
    args = _installer_args(tmp_path)

    install_module.install_pipeline(args, dry_run=False)

    assert not (legacy / "pipeline.py").exists()
    assert not (legacy / "adapters" / "export_dsh_templates.py").exists()
    assert not (legacy / "dsh-templates" / "sw-design.json").exists()
    assert (legacy / "flows" / "01-design.yaml").is_file()
    assert (legacy / "adapters" / "dsh.py").is_file()


def test_installation_record_tracks_adapters(tmp_path: Path) -> None:
    target = tmp_path / "workspace"
    manifest = {"name": "harness-multiagents", "version": "9.9.9"}
    record = target / ".harness" / "installation.json"

    package._record_installation(
        target, manifest, ("dsh",), "project", ["sw-setup", "sw-tdd-agent"]
    )
    first = record.read_bytes()
    value = json.loads(first)
    assert value["adapters"] == ["sw-setup", "sw-tdd-agent"]

    time.sleep(0.02)
    package._record_installation(
        target, manifest, ("dsh",), "project", ["sw-tdd-agent", "sw-setup"]
    )
    assert record.read_bytes() == first

    time.sleep(0.02)
    package._record_installation(
        target, manifest, ("dsh",), "project", ["sw-tdd-agent"]
    )
    assert json.loads(record.read_text())["adapters"] == ["sw-tdd-agent"]


def test_opencode_installs_only_selected_skills(tmp_path: Path) -> None:
    package._install_opencode(ROOT, tmp_path, False, ["sw-tdd-agent"])

    assert (tmp_path / "skills" / "sw-tdd-agent" / "SKILL.md").is_file()
    assert not (tmp_path / "skills" / "sw-controller").exists()
    assert (tmp_path / ".opencode" / "plugins" / "harness.js").is_file()


def test_package_install_honors_explicit_adapter_selection_in_dry_run(tmp_path: Path) -> None:
    target = tmp_path / "project"
    target.mkdir()
    result = package.install_package(
        ROOT,
        target,
        platforms=("dsh",),
        dry_run=True,
        python_executable=sys.executable,
        adapters=("sw-tdd-agent",),
    )
    assert result["adapters"] == ["sw-tdd-agent"]
