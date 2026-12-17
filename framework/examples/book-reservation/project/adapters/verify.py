#!/usr/bin/env python3
"""Demo adapter for test.verify@1.

Runs the service's unittest suite, writes the command and output to an
evidence log, and reports a structured result. A failing suite returns
status=failed and the flow stops before release.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _common import emit, fail, read_payload, relative, workspace, write_text

TESTS_RAN = re.compile(r"^Ran (\d+) tests? in ", re.MULTILINE)


def main() -> None:
    payload = read_payload()
    root = workspace(payload)
    inputs = payload.get("inputs") or {}
    service_rel = str(inputs.get("service_dir") or "services/reservation-service")
    service_dir = (root / service_rel).resolve()
    if not service_dir.is_relative_to(root):
        fail("invalid_service_dir", f"service_dir 越界: {service_rel}")
    if not service_dir.is_dir():
        fail("missing_service_dir", f"服务目录不存在: {service_rel}")

    command = [
        sys.executable,
        "-m",
        "unittest",
        "discover",
        "-s",
        "tests",
        "-t",
        ".",
        "-v",
    ]
    try:
        completed = subprocess.run(
            command,
            cwd=service_dir,
            capture_output=True,
            text=True,
            timeout=120,
        )
    except subprocess.TimeoutExpired:
        emit(
            "failed",
            outputs={"tests_run": 0, "tests_passed": False, "evidence": "knowledge/evidence/unittest.log"},
            diagnostics=[{"code": "unit_tests_timeout", "message": "单元测试超过 120 秒"}],
        )
        return

    combined = (completed.stdout or "") + (completed.stderr or "")
    match = TESTS_RAN.search(combined)
    tests_run = int(match.group(1)) if match else 0
    passed = completed.returncode == 0

    log_path = root / "knowledge" / "evidence" / "unittest.log"
    log_text = (
        f"$ {' '.join(command)}\n"
        f"[cwd] {relative(payload, service_dir)}\n"
        f"[exit] {completed.returncode}\n"
        "\n--- stdout ---\n"
        f"{completed.stdout}\n"
        "\n--- stderr ---\n"
        f"{completed.stderr}\n"
    )
    write_text(log_path, log_text)
    evidence = [{"kind": "test_log", "path": relative(payload, log_path)}]
    outputs = {
        "tests_passed": passed,
        "tests_run": tests_run,
        "returncode": completed.returncode,
        "evidence": relative(payload, log_path),
    }
    if passed:
        emit("succeeded", outputs=outputs, evidence=evidence)
        return

    tail = combined.strip()[-1000:]
    emit(
        "failed",
        outputs=outputs,
        evidence=evidence,
        diagnostics=[
            {
                "code": "unit_tests_failed",
                "message": f"单元测试失败（exit {completed.returncode}）: {tail}",
            }
        ],
    )


if __name__ == "__main__":
    main()
