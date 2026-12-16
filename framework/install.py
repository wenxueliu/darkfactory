#!/usr/bin/env python3
"""Install or build the Harness framework independently of the skill pack.

This entry point owns the kernel, runtime, document contracts, and the default
control-plane template. It does not install skill adapters; those belong to the
separate skill pack installer.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
SOURCE_PIPELINE = SCRIPT_DIR / "pipeline"
KERNEL_SOURCE = SCRIPT_DIR / "kernel"
RUNTIME_SOURCE = SCRIPT_DIR / "runtime"
CONTRACTS_SOURCE = SCRIPT_DIR / "contracts"

DOCUMENT_CONTRACTS_DIST = "harness_document_contracts"
DOCUMENT_CONTRACTS_NAME = "harness-document-contracts"
DOCUMENT_CONTRACTS_VERSION = "1.0.0"
CLOSED_LOOP_DIST = "harness_closed_loop"
CLOSED_LOOP_NAME = "harness-closed-loop"
CLOSED_LOOP_VERSION = "0.1.0"
CLOSED_LOOP_RUNTIME_DIST = "harness_closed_loop_runtime"
CLOSED_LOOP_RUNTIME_NAME = "harness-closed-loop-runtime"
CLOSED_LOOP_RUNTIME_VERSION = "0.1.0"
RUNTIME_MODULES = {"yaml": "PyYAML>=6.0"}

LEGACY_PIPELINE_PATHS = (
    "pipeline.py",
    "adapters/export_dsh_templates.py",
)


class InstallError(RuntimeError):
    """Raised when the framework machine layer cannot be installed."""


def info(message: str) -> None:
    print(f"  {message}")


def warn(message: str) -> None:
    print(f"WARN: {message}", file=sys.stderr)


def _resolve_framework_root(source_root: str | Path | None = None) -> Path:
    """Accept either a framework root or a checkout root containing framework/."""
    root = Path(source_root).resolve() if source_root is not None else SCRIPT_DIR.resolve()
    for candidate in (root, root / "framework"):
        if (candidate / "kernel" / "closed_loop").is_dir():
            return candidate
    return root


def _wheel_record_hash(data: bytes) -> str:
    digest = hashlib.sha256(data).digest()
    encoded = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return f"sha256={encoded}"


def _build_pure_python_wheel(
    output_dir: Path,
    source_root: Path,
    package_name: str,
    distribution: str,
    name: str,
    version: str,
    summary: str,
) -> Path:
    """Build a pure-Python wheel without setuptools for offline installation."""
    package_dir = Path(source_root) / package_name
    if not package_dir.is_dir():
        raise InstallError(f"{package_name}/ not found under {source_root}")

    output_dir.mkdir(parents=True, exist_ok=True)
    wheel_name = f"{distribution}-{version}-py3-none-any.whl"
    wheel_path = output_dir / wheel_name
    dist_info = f"{distribution}-{version}.dist-info"

    entries: list[tuple[str, bytes]] = []
    for path in sorted(package_dir.rglob("*")):
        if path.is_dir() or path.suffix in {".pyc", ".pyo"}:
            continue
        if "__pycache__" in path.parts:
            continue
        relative = path.relative_to(source_root).as_posix()
        entries.append((relative, path.read_bytes()))

    metadata = (
        "Metadata-Version: 2.1\n"
        f"Name: {name}\n"
        f"Version: {version}\n"
        f"Summary: {summary}\n"
        "Requires-Python: >=3.10\n"
        "Requires-Dist: PyYAML>=6.0\n"
    )
    wheel_metadata = (
        "Wheel-Version: 1.0\n"
        "Generator: harness-framework-installer\n"
        "Root-Is-Purelib: true\n"
        "Tag: py3-none-any\n"
    )
    entries.append((f"{dist_info}/METADATA", metadata.encode("utf-8")))
    entries.append((f"{dist_info}/WHEEL", wheel_metadata.encode("utf-8")))
    record_lines = [
        f"{name},{_wheel_record_hash(data)},{len(data)}" for name, data in entries
    ]
    record_lines.append(f"{dist_info}/RECORD,,")
    entries.append(
        (f"{dist_info}/RECORD", ("\n".join(record_lines) + "\n").encode("utf-8"))
    )
    with zipfile.ZipFile(wheel_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries:
            archive.writestr(name, data)
    return wheel_path


def _package_source(source_root: str | Path | None, relative: str) -> Path:
    return _resolve_framework_root(source_root) / relative


def build_document_contracts_wheel(
    output_dir: Path, source_root: Path | None = None
) -> Path:
    return _build_pure_python_wheel(
        Path(output_dir),
        _package_source(source_root, "contracts"),
        "document_contracts",
        DOCUMENT_CONTRACTS_DIST,
        DOCUMENT_CONTRACTS_NAME,
        DOCUMENT_CONTRACTS_VERSION,
        "Machine-layer document contract resolver and validator for Harness",
    )


def build_closed_loop_wheel(
    output_dir: Path, source_root: Path | None = None
) -> Path:
    return _build_pure_python_wheel(
        Path(output_dir),
        _package_source(source_root, "kernel"),
        "closed_loop",
        CLOSED_LOOP_DIST,
        CLOSED_LOOP_NAME,
        CLOSED_LOOP_VERSION,
        "Skill-independent closed-loop kernel for Harness",
    )


def build_closed_loop_runtime_wheel(
    output_dir: Path, source_root: Path | None = None
) -> Path:
    return _build_pure_python_wheel(
        Path(output_dir),
        _package_source(source_root, "runtime"),
        "closed_loop_runtime",
        CLOSED_LOOP_RUNTIME_DIST,
        CLOSED_LOOP_RUNTIME_NAME,
        CLOSED_LOOP_RUNTIME_VERSION,
        "Runtime scheduler, service locks, and engine adapters for Harness",
    )


def _module_available(python_executable: str, module: str) -> bool:
    result = subprocess.run(
        [python_executable, "-c", f"import {module}"],
        capture_output=True,
        text=True,
    )
    return result.returncode == 0


def _pip_install(
    python_executable: str,
    packages: list[str],
    *,
    break_system_packages: bool,
    user: bool,
    extra_args: tuple[str, ...] = (),
) -> subprocess.CompletedProcess:
    command = [
        python_executable,
        "-m",
        "pip",
        "install",
        "--quiet",
        "--no-input",
        "--disable-pip-version-check",
    ]
    if user and python_executable == sys.executable and sys.prefix == sys.base_prefix:
        command.append("--user")
    if break_system_packages:
        command.append("--break-system-packages")
    command.extend(extra_args)
    command.extend(packages)
    return subprocess.run(command, capture_output=True, text=True)


def _pip_failure_hint(result: subprocess.CompletedProcess) -> str:
    stderr = (result.stderr or "").strip()
    if "externally-managed-environment" in stderr:
        return (
            "This interpreter is externally managed (PEP 668). Create a virtualenv "
            "and install from it, or re-run with --break-system-packages."
        )
    if "No module named pip" in stderr:
        return "pip is not available for this interpreter; install pip or use a virtualenv."
    return stderr.splitlines()[-1] if stderr else "pip returned a non-zero exit code."


def install_machine_layer(
    python_executable: str = sys.executable,
    *,
    source_root: str | Path | None = None,
    break_system_packages: bool = False,
    user: bool = False,
    dry_run: bool = False,
) -> dict[str, str]:
    """Install the kernel, runtime, and document-contract wheels."""
    if dry_run:
        info(
            f"[machine layer] pip install {DOCUMENT_CONTRACTS_NAME} "
            f"{CLOSED_LOOP_NAME} {CLOSED_LOOP_RUNTIME_NAME} -> {python_executable}"
        )
        return {"status": "DRY_RUN", "python": python_executable}

    for module, requirement in RUNTIME_MODULES.items():
        if _module_available(python_executable, module):
            continue
        info(f"[machine layer] installing runtime dependency {requirement}")
        result = _pip_install(
            python_executable,
            [requirement],
            break_system_packages=break_system_packages,
            user=user,
            extra_args=("--no-input",),
        )
        if result.returncode != 0:
            raise InstallError(
                f"Cannot install {requirement} for {python_executable}: "
                f"{_pip_failure_hint(result)}"
            )

    with tempfile.TemporaryDirectory(prefix="harness-framework-wheel-") as temporary:
        wheels = [
            build_document_contracts_wheel(Path(temporary), source_root),
            build_closed_loop_wheel(Path(temporary), source_root),
            build_closed_loop_runtime_wheel(Path(temporary), source_root),
        ]
        result = _pip_install(
            python_executable,
            [str(wheel) for wheel in wheels],
            break_system_packages=break_system_packages,
            user=user,
            extra_args=("--no-index", "--no-deps", "--force-reinstall"),
        )
    if result.returncode != 0:
        raise InstallError(
            f"Cannot install machine-layer packages: {_pip_failure_hint(result)}"
        )
    for module, distribution in (
        ("document_contracts", DOCUMENT_CONTRACTS_NAME),
        ("closed_loop", CLOSED_LOOP_NAME),
        ("closed_loop_runtime", CLOSED_LOOP_RUNTIME_NAME),
    ):
        if not _module_available(python_executable, module):
            raise InstallError(
                f"{distribution} was installed but is not importable by "
                f"{python_executable}. Install with the interpreter that `python3` resolves to."
            )
    info(
        f"[machine layer] {DOCUMENT_CONTRACTS_NAME}, {CLOSED_LOOP_NAME}, and "
        f"{CLOSED_LOOP_RUNTIME_NAME} installed into {python_executable}"
    )
    return {
        "status": "READY",
        "python": python_executable,
        "version": DOCUMENT_CONTRACTS_VERSION,
        "closed_loop_version": CLOSED_LOOP_VERSION,
        "closed_loop_runtime_version": CLOSED_LOOP_RUNTIME_VERSION,
    }


def install_pipeline(
    args: argparse.Namespace, dry_run: bool, *, source_root: Path | None = None
) -> None:
    """Copy the project-scoped control plane into the target project."""
    if getattr(args, "user", False):
        warn("pipeline/ is project-scoped; skipped for --user install")
        return
    target = getattr(args, "target", None)
    if target is None:
        warn("pipeline/ install skipped: no project target")
        return
    source = _resolve_framework_root(source_root) / "pipeline"
    if not source.is_dir():
        warn(f"pipeline/ not found at {source}; skipping control plane.")
        return
    destination = Path(target) / "pipeline"
    if dry_run:
        info(f"[pipeline] {source} -> {destination}/")
        return
    shutil.copytree(
        source,
        destination,
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache"),
    )
    for relative in LEGACY_PIPELINE_PATHS:
        legacy = destination / relative
        if legacy.is_file():
            legacy.unlink()
    for legacy_json in (destination / "dsh-templates").glob("sw-*.json"):
        legacy_json.unlink()
    print(f"SUCCESS: [pipeline] Installed control plane to {destination}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="framework/install.py",
        description="Install the Harness framework: kernel, runtime, contracts, and pipeline template",
    )
    parser.add_argument("--target", type=Path, default=Path("."))
    parser.add_argument("--user", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--break-system-packages", action="store_true")
    parser.add_argument("--skip-machine-layer", action="store_true")
    parser.add_argument("--skip-pipeline", action="store_true")
    args = parser.parse_args(argv)
    try:
        if not args.skip_machine_layer:
            install_machine_layer(
                sys.executable,
                break_system_packages=args.break_system_packages,
                user=args.user,
                dry_run=args.dry_run,
            )
        if not args.skip_pipeline:
            install_pipeline(args, args.dry_run)
    except InstallError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
