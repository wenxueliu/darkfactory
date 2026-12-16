from __future__ import annotations

import ast
from pathlib import Path

import closed_loop
import closed_loop_runtime


ROOT = Path(__file__).resolve().parents[1]


def test_kernel_package_does_not_contain_runtime_drivers() -> None:
    kernel = Path(closed_loop.__file__).resolve().parent
    for name in ("scheduler.py", "locks.py", "engines.py", "runner.py", "check_runner.py"):
        assert not (kernel / name).exists(), f"runtime module leaked into kernel: {name}"
    runtime = Path(closed_loop_runtime.__file__).resolve().parent
    for name in ("scheduler.py", "locks.py", "engines.py", "runner.py", "check_runner.py"):
        assert (runtime / name).is_file(), f"runtime module missing: {name}"


def test_kernel_never_imports_the_runtime_package() -> None:
    kernel = Path(closed_loop.__file__).resolve().parent
    for path in kernel.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        imported: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.append(node.module)
        assert not any(
            name == "closed_loop_runtime" or name.startswith("closed_loop_runtime.")
            for name in imported
        ), f"kernel module imports runtime: {path.name}"


def test_runtime_depends_on_kernel_contracts() -> None:
    runtime = Path(closed_loop_runtime.__file__).resolve().parent
    texts = "\n".join(
        path.read_text(encoding="utf-8") for path in runtime.glob("*.py")
    )
    assert "from closed_loop." in texts
