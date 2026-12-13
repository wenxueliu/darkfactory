from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "sw-traceability" / "SKILL.md"
SCHEMA = ROOT / "skills" / "sw-traceability" / "references" / "test-case-schema.md"
RULES = ROOT / "skills" / "sw-traceability" / "references" / "traceability-rules.md"
SCRIPT = ROOT / "skills" / "sw-traceability" / "scripts" / "trace.py"

SPEC = importlib.util.spec_from_file_location("harness_trace", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
trace = importlib.util.module_from_spec(SPEC)
sys.modules["harness_trace"] = trace
SPEC.loader.exec_module(trace)


def _workspace(tmp_path: Path) -> Path:
    project = tmp_path / "project"
    requirement = project / "knowledge" / "requirements" / "REQ-20261213-001"
    (project / "knowledge" / "test-cases").mkdir(parents=True)
    requirement.mkdir(parents=True)
    (project / "knowledge" / "requirements-tracker.yaml").write_text(
        yaml.safe_dump(
            {
                "requirements": [
                    {
                        "id": "REQ-20261213-001",
                        "title": "Demo",
                        "current_phase": "test",
                        "status": "active",
                        "phases": {},
                    }
                ]
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    (requirement / "requirement.md").write_text(
        "| ID | 关联 US | 标准 | 验证方式 |\n"
        "|----|---------|------|---------|\n"
        "| AC-1 | US-1 | 拒绝负数金额 | 自动化 |\n"
        "| AC-2 | US-1 | 下单成功返回订单号 | 自动化 |\n",
        encoding="utf-8",
    )
    return project


def _write_l1(project: Path, **overrides: object) -> None:
    case = {
        "schema_version": 1,
        "id": "TC-REQ-20261213-001-L1-001",
        "legacy_ids": ["UT-order-001"],
        "requirement_id": "REQ-20261213-001",
        "ac_ids": ["AC-1"],
        "layer": "L1_UT",
        "service_id": "order-service",
        "title": "拒绝负数金额",
        "status": "active",
        "asset": {
            "test_file": "tests/unit/test_order.py",
            "test_method": "test_reject_negative",
        },
        "guards": [],
        "last_run": {"at": None, "result": "not_run", "evidence": None, "run_id": None},
        "created_at": "2026-12-13",
        "updated_at": "2026-12-13",
    }
    case.update(overrides)
    (project / "knowledge" / "test-cases" / f"{case['id']}.yaml").write_text(
        yaml.safe_dump(case, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )


def _write_l2(project: Path) -> None:
    case = {
        "schema_version": 1,
        "id": "TC-REQ-20261213-001-L2-001",
        "requirement_id": "REQ-20261213-001",
        "ac_ids": ["AC-2"],
        "layer": "L2_API",
        "service_id": "order-service",
        "title": "创建订单",
        "status": "active",
        "asset": {
            "collection": "knowledge/designs/REQ-20261213-001/services/order-service/tests/collection.json",
            "request_name": "Create order",
        },
        "guards": [],
        "last_run": {"at": None, "result": "not_run", "evidence": None},
    }
    (project / "knowledge" / "test-cases" / f"{case['id']}.yaml").write_text(
        yaml.safe_dump(case, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )


def _write_e2e(project: Path) -> None:
    document = {
        "schema_version": 1,
        "requirement_id": "REQ-20261213-001",
        "cases": [
            {
                "id": "TC-REQ-20261213-001-L3-001",
                "legacy_ids": ["E2E-CART-001"],
                "requirement_id": "REQ-20261213-001",
                "ac_ids": ["AC-2"],
                "layer": "L3_UI",
                "service_id": "web",
                "title": "下单成功",
                "category": "functional",
                "subcategory": "happy",
                "priority": "P0",
                "status": "active",
                "journey": "加购 → 下单",
                "given": ["users 存在 id=e2e-u-001"],
                "when": ["click data-testid=buy-btn"],
                "then": ["显示 支付成功"],
                "cleanup": ["DELETE FROM orders WHERE user_id=e2e-u-001"],
                "selectors": [{"step": 1, "target": "data-testid=buy-btn", "action": "click"}],
                "guards": [],
                "last_run": {"at": None, "result": "not_run", "evidence": None},
            }
        ],
    }
    (project / "knowledge" / "requirements" / "REQ-20261213-001" / "e2e-cases.yaml").write_text(
        yaml.safe_dump(document, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )


def test_traceability_skill_declares_contract_and_dependencies() -> None:
    content = SKILL.read_text(encoding="utf-8")
    frontmatter = yaml.safe_load(content.split("---", 2)[1])

    assert frontmatter["metadata"]["version"] == "1.0.0"
    names = {item["name"] for item in frontmatter["metadata"]["external_dependencies"]}
    assert {"trace.py", "PyYAML", "sw-issue-manager"} <= names
    for section in (
        "## Input Contract",
        "## External Dependency Metadata",
        "## Output Contract",
        "## Acceptance Criteria",
    ):
        assert section in content


def test_schema_and_rules_define_the_contract() -> None:
    schema = SCHEMA.read_text(encoding="utf-8")
    rules = RULES.read_text(encoding="utf-8")

    assert "TC-{REQ}-{L1|L2|L3}-{NNN}" in schema
    assert "legacy_ids" in schema
    assert "knowledge/requirements/{REQ}/e2e-cases.yaml" in schema
    assert "不被接受" in rules
    assert "guard_gaps" in rules
    assert "max-age-days" in rules


def test_validate_accepts_shard_and_e2e_sources(tmp_path: Path, capsys) -> None:
    project = _workspace(tmp_path)
    _write_l1(project)
    _write_e2e(project)

    assert trace.cmd_validate(project, None, True) == 0
    payload = yaml.safe_load(capsys.readouterr().out)
    assert payload["passed"] is True
    assert payload["cases"] == 2


def test_unknown_ac_and_l3_shard_are_rejected(tmp_path: Path, capsys) -> None:
    project = _workspace(tmp_path)
    _write_l1(project, ac_ids=["AC-99"])
    (project / "knowledge" / "test-cases" / "TC-REQ-20261213-001-L3-009.yaml").write_text(
        yaml.safe_dump(
            {
                "schema_version": 1,
                "id": "TC-REQ-20261213-001-L3-009",
                "requirement_id": "REQ-20261213-001",
                "ac_ids": ["AC-1"],
                "layer": "L3_UI",
                "service_id": "web",
                "title": "bad shard",
                "status": "active",
                "given": ["a"], "when": ["b"], "then": ["c"], "cleanup": ["d"],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    assert trace.cmd_validate(project, None, True) == 1
    payload = yaml.safe_load(capsys.readouterr().out)
    codes = {item["code"] for item in payload["findings"]}
    assert "TC_AC_UNKNOWN" in codes
    assert "TC_L3_SHARD" in codes


def test_derive_reports_coverage_and_check_enforces_execution(tmp_path: Path, capsys) -> None:
    project = _workspace(tmp_path)
    _write_l1(project)
    _write_e2e(project)

    assert trace.cmd_derive(project, "REQ-20261213-001", True) == 1
    report = yaml.safe_load(
        (project / "knowledge" / "requirements" / "REQ-20261213-001"
         / "traceability.yaml").read_text(encoding="utf-8")
    )
    assert report["summary"]["acs_covered"] == 2
    assert report["gates"]["execution"] == "FAIL"
    tracker = yaml.safe_load(
        (project / "knowledge" / "requirements-tracker.yaml").read_text(encoding="utf-8")
    )
    assert tracker["requirements"][0]["verification"]["ac_coverage"] == {"covered": 2, "total": 2}

    assert trace.cmd_record_run(project, "TC-REQ-20261213-001-L1-001", "pass",
                               "logs/unit.xml", "run-1") == 0
    assert trace.cmd_record_run(project, "TC-REQ-20261213-001-L3-001", "pass",
                               "logs/e2e.json", "run-2") == 0
    capsys.readouterr()

    assert trace.cmd_check(project, "REQ-20261213-001", 14, True, True) == 0
    payload = yaml.safe_load(capsys.readouterr().out)
    assert payload["passed"] is True
    assert payload["gates"]["execution"] == "PASS"

    report = yaml.safe_load(
        (project / "knowledge" / "requirements" / "REQ-20261213-001"
         / "traceability.yaml").read_text(encoding="utf-8")
    )
    assert report["summary"]["cases_passing"] == 2
    assert report["gates"]["passed"] is True


def test_record_run_rejects_unknown_case(tmp_path: Path) -> None:
    project = _workspace(tmp_path)
    _write_l1(project)
    try:
        trace.cmd_record_run(project, "TC-REQ-20261213-001-L1-999", "pass", "x", None)
    except trace.TraceError as exc:
        assert "not found" in str(exc)
    else:  # pragma: no cover - defensive
        raise AssertionError("unknown case must be rejected")


def test_collect_junit_maps_results_by_method(tmp_path: Path, capsys) -> None:
    project = _workspace(tmp_path)
    _write_l1(project)
    logs = project / "logs"
    logs.mkdir()
    failing = logs / "junit-fail.xml"
    failing.write_text(
        "<?xml version='1.0' encoding='UTF-8'?>"
        "<testsuites timestamp='2026-12-13T08:00:00'>"
        "<testsuite name='pytest' tests='1' failures='1'>"
        "<testcase classname='tests.unit.test_order' name='test_reject_negative' "
        "file='tests/unit/test_order.py'><failure message='boom'/></testcase>"
        "</testsuite></testsuites>",
        encoding="utf-8",
    )

    assert trace.cmd_collect(project, "REQ-20261213-001", "junit", "logs/junit-fail.xml",
                             False, False) == 0
    payload = yaml.safe_load(capsys.readouterr().out)
    assert payload["updated"] == 1
    assert payload["failure_candidates"][0]["case_id"] == "TC-REQ-20261213-001-L1-001"
    assert "issue.py new" in payload["failure_candidates"][0]["suggested_command"]
    case = yaml.safe_load(
        (project / "knowledge" / "test-cases" / "TC-REQ-20261213-001-L1-001.yaml")
        .read_text(encoding="utf-8")
    )
    assert case["last_run"]["result"] == "fail"
    assert case["last_run"]["at"].startswith("2026-12-13T08:00:00")

    passing = logs / "junit-pass.xml"
    passing.write_text(
        "<?xml version='1.0' encoding='UTF-8'?>"
        "<testsuites timestamp='2026-12-13T09:00:00'>"
        "<testsuite name='pytest' tests='1' failures='0'>"
        "<testcase classname='tests.unit.test_order' name='test_reject_negative' "
        "file='tests/unit/test_order.py'/></testsuite></testsuites>",
        encoding="utf-8",
    )
    assert trace.cmd_collect(project, "REQ-20261213-001", "junit", "logs/junit-pass.xml",
                             False, False) == 0
    case = yaml.safe_load(
        (project / "knowledge" / "test-cases" / "TC-REQ-20261213-001-L1-001.yaml")
        .read_text(encoding="utf-8")
    )
    assert case["last_run"]["result"] == "pass"
    capsys.readouterr()


def test_collect_strict_flags_unmapped_tests(tmp_path: Path, capsys) -> None:
    project = _workspace(tmp_path)
    _write_l1(project)
    logs = project / "logs"
    logs.mkdir()
    (logs / "junit.xml").write_text(
        "<?xml version='1.0' encoding='UTF-8'?>"
        "<testsuites><testsuite><testcase classname='x' name='unknown_test'/></testsuite></testsuites>",
        encoding="utf-8",
    )
    assert trace.cmd_collect(project, "REQ-20261213-001", "junit", "logs/junit.xml",
                             True, False) == 1
    payload = yaml.safe_load(capsys.readouterr().out)
    assert payload["unmatched"] == 1
    assert payload["updated"] == 0


def test_collect_newman_maps_requests_to_l2_cases(tmp_path: Path, capsys) -> None:
    project = _workspace(tmp_path)
    _write_l2(project)
    logs = project / "logs"
    logs.mkdir()
    (logs / "newman.json").write_text(
        json.dumps({
            "run": {
                "executions": [{"item": {"name": "Create order"}}],
                "failures": [{"source": {"name": "Create order"}}],
                "timings": {"started": 1765600000000},
            }
        }),
        encoding="utf-8",
    )
    assert trace.cmd_collect(project, "REQ-20261213-001", "newman", "logs/newman.json",
                             False, False) == 0
    capsys.readouterr()
    case = yaml.safe_load(
        (project / "knowledge" / "test-cases" / "TC-REQ-20261213-001-L2-001.yaml")
        .read_text(encoding="utf-8")
    )
    assert case["last_run"]["result"] == "fail"


def _write_issue(project: Path, issue_id: str, *, guards: list[str],
                 status: str = "reported", proof: dict | None = None,
                 knowledge_entry: str | None = None,
                 recurrence_of: str | None = None) -> None:
    directory = project / "knowledge" / "issues" / issue_id
    directory.mkdir(parents=True)
    (directory / "issue.yaml").write_text(
        yaml.safe_dump({
            "schema_version": 1,
            "id": issue_id,
            "title": "demo",
            "status": status,
            "severity": "P1",
            "source": "iteration-test",
            "requirement_id": "REQ-20261213-001",
            "ac_ids": ["AC-1"],
            "service_id": "order-service",
            "escaped_from": "L1_UT",
            "root_cause_class": "logic",
            "fingerprint": "abc",
            "guards": guards,
            "guard_proof": proof or {},
            "knowledge_entry": knowledge_entry,
            "recurrence_of": recurrence_of,
            "created_at": "2026-12-13T08:00:00+00:00",
            "updated_at": "2026-12-13T08:00:00+00:00",
        }, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )


def test_select_minimal_set_by_changed_file_service_and_ac(tmp_path: Path, capsys) -> None:
    project = _workspace(tmp_path)
    _write_l1(project)
    _write_l2(project)
    _write_e2e(project)

    assert trace.cmd_select(project, "REQ-20261213-001",
                            changed_files=["tests/unit/test_order.py"],
                            services=[], acs=[], layers=[],
                            command_template="pytest {file}::{method}",
                            as_json=True) == 0
    payload = json.loads(capsys.readouterr().out)
    assert [item["case_id"] for item in payload["selected"]] == [
        "TC-REQ-20261213-001-L1-001"
    ]
    assert payload["selected"][0]["command"] == "pytest tests/unit/test_order.py::test_reject_negative"

    assert trace.cmd_select(project, "REQ-20261213-001", changed_files=[],
                            services=["order-service"], acs=[], layers=[],
                            command_template=None, as_json=True) == 0
    payload = json.loads(capsys.readouterr().out)
    assert {item["case_id"] for item in payload["selected"]} == {
        "TC-REQ-20261213-001-L1-001",
        "TC-REQ-20261213-001-L2-001",
    }

    assert trace.cmd_select(project, "REQ-20261213-001", changed_files=[],
                            services=[], acs=["AC-2"], layers=[],
                            command_template=None, as_json=True) == 0
    payload = json.loads(capsys.readouterr().out)
    assert {item["case_id"] for item in payload["selected"]} == {
        "TC-REQ-20261213-001-L2-001",
        "TC-REQ-20261213-001-L3-001",
    }

    assert trace.cmd_select(project, "REQ-20261213-001", changed_files=[],
                            services=[], acs=[], layers=["L3_UI"],
                            command_template=None, as_json=True) == 0
    payload = json.loads(capsys.readouterr().out)
    assert [item["case_id"] for item in payload["selected"]] == [
        "TC-REQ-20261213-001-L3-001"
    ]


def test_select_always_includes_open_issue_guards(tmp_path: Path, capsys) -> None:
    project = _workspace(tmp_path)
    _write_l1(project)
    _write_l2(project)
    _write_issue(project, "ISS-20261213-001",
                 guards=["TC-REQ-20261213-001-L1-001"])

    assert trace.cmd_select(project, "REQ-20261213-001",
                            changed_files=["knowledge/designs/REQ-20261213-001/services/order-service/tests/collection.json"],
                            services=[], acs=[], layers=[],
                            command_template=None, as_json=True) == 0
    payload = json.loads(capsys.readouterr().out)
    ids = {item["case_id"] for item in payload["selected"]}
    assert "TC-REQ-20261213-001-L2-001" in ids
    assert "TC-REQ-20261213-001-L1-001" in ids
    l1 = next(item for item in payload["selected"]
              if item["case_id"] == "TC-REQ-20261213-001-L1-001")
    assert "open_issue_guard" in l1["reasons"]


def test_metrics_aggregates_and_enforces_thresholds(tmp_path: Path, capsys) -> None:
    project = _workspace(tmp_path)
    _write_l1(project)
    _write_e2e(project)
    _write_issue(project, "ISS-20261213-001",
                 guards=["TC-REQ-20261213-001-L1-001"], status="reported")

    metrics = trace.compute_metrics(project)
    assert metrics["requirements"]["total"] == 1
    assert metrics["acs"]["coverage"] == 1.0
    assert metrics["issues"]["open"] == 1
    assert metrics["issues"]["guard_binding"] == 1.0

    report = project / "knowledge" / "reports" / "metrics.md"
    assert trace.cmd_metrics(project, 14, "knowledge/reports/metrics.md",
                             True, False, 1.0, 0, 1.0) == 0
    assert report.is_file()
    assert "追溯与质量度量" in report.read_text(encoding="utf-8")

    capsys.readouterr()
    assert trace.cmd_metrics(project, 14, None, False, True, 1.0, 0, 1.0) == 1


def test_collect_browser_results_by_case_id(tmp_path: Path, capsys) -> None:
    project = _workspace(tmp_path)
    _write_e2e(project)
    results = project / "browser-e2e-results.yaml"
    results.write_text(
        yaml.safe_dump({
            "requirement_id": "REQ-20261213-001",
            "executed_at": "2026-12-13T10:00:00+00:00",
            "tests": [
                {"case_id": "TC-REQ-20261213-001-L3-001", "status": "failed"},
                {"id": "TC-REQ-20261213-001-L3-999", "status": "passed"},
            ],
        }, sort_keys=False),
        encoding="utf-8",
    )

    assert trace.cmd_collect(project, "REQ-20261213-001", "browser",
                             "browser-e2e-results.yaml", False, False) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["updated"] == 1
    assert payload["unmatched"] == 1
    case = yaml.safe_load(
        (project / "knowledge" / "requirements" / "REQ-20261213-001"
         / "e2e-cases.yaml").read_text(encoding="utf-8")
    )["cases"][0]
    assert case["last_run"]["result"] == "fail"


def test_check_flags_missing_guard_evidence(tmp_path: Path, capsys) -> None:
    project = _workspace(tmp_path)
    _write_l1(project)
    _write_issue(
        project, "ISS-20261213-001", status="closed",
        guards=["TC-REQ-20261213-001-L1-001"],
        proof={"fails_before": "knowledge/missing-before.log",
               "passes_after": "knowledge/missing-after.log"},
        knowledge_entry="knowledge/missing-lesson.md",
    )

    assert trace.cmd_check(project, "REQ-20261213-001", 14, False, True) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["gates"]["issue_closure"] == "FAIL"
    assert payload["passed"] is False


def test_risk_weighted_selection_orders_by_issue_history(tmp_path: Path, capsys) -> None:
    project = _workspace(tmp_path)
    _write_l1(project)
    _write_l2(project)
    _write_issue(project, "ISS-20261213-001", status="reported",
                 guards=["TC-REQ-20261213-001-L2-001"])

    assert trace.cmd_select(project, "REQ-20261213-001", changed_files=[],
                            services=[], acs=[], layers=[],
                            command_template=None, as_json=True,
                            risk_weighted=True, top=1) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["selected"][0]["case_id"] == "TC-REQ-20261213-001-L2-001"
    assert payload["selected"][0]["risk_score"] >= 5

    assert trace.cmd_select(project, "REQ-20261213-001", changed_files=[],
                            services=[], acs=[], layers=[],
                            command_template=None, as_json=True, top=1) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["selected"][0]["case_id"] == "TC-REQ-20261213-001-L1-001"
