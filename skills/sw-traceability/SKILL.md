---
name: sw-traceability
description: "黑灯工厂需求-用例追溯 Agent。Use when registering test cases, deriving requirement/AC coverage, checking traceability gates, or reporting uncovered ACs and guard gaps. [trigger: 追溯, 追溯矩阵, 需求覆盖, 用例覆盖, traceability, AC coverage, 覆盖率, 孤儿用例]"
metadata:
  version: "1.0.0"
  external_dependencies:
    - name: closed_loop
      version: "0.1.0"
      type: TOOL
      required: true
      purpose: validate case shards, record runs, derive traceability reports, and evaluate gates
    - name: PyYAML
      version: ">=6.0"
      type: LIBRARY
      required: true
      purpose: read and write case shards, E2E documents, tracker, and reports
    - name: sw-tdd-agent
      version: "*"
      type: SKILL
      required: false
      purpose: produce L1/L2 case shards and record their execution results
    - name: sw-e2e-designer
      version: "*"
      type: SKILL
      required: false
      purpose: produce structured L3 cases in e2e-cases.yaml
    - name: sw-issue-manager
      version: "*"
      type: SKILL
      required: false
      purpose: own defect records referenced by case guards
    - name: sw-controller
      version: "*"
      type: SKILL
      required: false
      purpose: consume traceability gates during phase transitions
---

# 黑灯工厂追溯管理 (sw-traceability)

## Overview

This Skill owns the **requirement → acceptance criterion → test case → execution
result** chain. It defines the only accepted case schema, keeps the case
registry consistent while parallel worktrees add cases, derives the
per-requirement traceability report, and evaluates the gates that the
controller and delivery manager rely on.

**Mission:** make “every AC is covered by an executed, passing case” a
machine-checked fact instead of a hand-written table.

**Contract version:** `1.0.0`.

## Identity and Principles

- **Cases declare requirements** — a case carries `requirement_id` and
  `ac_ids`; the matrix is derived, never maintained by hand.
- **Derived files are disposable** — `index.yaml`, `traceability.yaml`, and
  `traceability.md` can be regenerated at any time and must never be edited.
- **Shards prevent conflicts** — one L1/L2 case per file, so parallel
  worktrees never merge-conflict on a shared registry.
- **Evidence over assertion** — `last_run.result: pass` without a timestamp
  and evidence path is treated as `not_run`.
- **Scripts own the math, humans own the semantics** — layer sufficiency is a
  design-gate judgment; coverage, freshness, and gaps are computed.
- **No silent deletions** — failing or obsolete cases are quarantined or
  superseded with a reason, never removed to make a gate green.

## Input Contract

| Input | Required | Description |
|---|---:|---|
| `operation` | Yes | `validate`, `index`, `derive`, `check`, `record-run`, or `orphans`. |
| `project_root` | No | Workspace root; defaults to the current workspace. |
| `requirement_id` | For `derive`/`check` | Requirement whose coverage is derived or gated. |
| `case_id` | For `record-run` | Stable case id written by the executor. |
| `result` | For `record-run` | `pass`, `fail`, `skipped`, `not_run`, or `partial`. |
| `evidence` | For `record-run` | Path to logs, JUnit XML, screenshots, or a report. |
| `max_age_days` | No | Freshness window; defaults to 14 (delivery may use 7). |
| `paths` | No | Semantic path overrides per `references/path-defaults.yaml`. |

Required upstream evidence:

- `knowledge/requirements-tracker.yaml` exists and contains the requirement;
- `knowledge/requirements/{requirement_id}/requirement.md` defines the ACs;
- case assets point at real files/collections (checked at execution time).

Missing tracker returns `BLOCKED` for `check`; missing requirement document
makes `ac_coverage` fail rather than guessing.

## External Dependency Metadata

`closed_loop trace` and PyYAML are required. Optional Skills must be recorded as
`USED`, `SKIPPED`, or `NOT_REQUESTED` with reason, impact, and fallback.

Fallbacks:

- `closed_loop trace` missing or PyYAML unavailable → `BLOCKED`; do not hand-write the
  derived reports;
- `sw-tdd-agent` unavailable → L1/L2 shards may already exist; validate and
  gate them, but do not invent execution results;
- `sw-e2e-designer` unavailable → L3 coverage is reported as a gap;
- `sw-issue-manager` unavailable → validate case `guards` only as identifiers,
  and report guard closure as `NOT_CHECKED`.

## On Activation

### Step 0: Resolve paths

Load `references/path-defaults.yaml` and `references/path-resolution.md`.
Resolve the case root, requirement document, E2E document, tracker, issue root,
and derived report targets. Report the effective paths.

### Step 1: Validate the case sources

Run `python3 -m closed_loop trace validate --project-root {project_root} [--requirement {id}]`.
Every error is blocking: fix the shard or the E2E document before deriving.
Warnings (unknown guard ids, orphan ACs) are carried into the report.

### Step 2: Derive coverage

Run `python3 -m closed_loop trace derive --requirement {id} [--update-tracker]`.
This writes `knowledge/test-cases/index.yaml`, the requirement's
`traceability.yaml`, and `traceability.md`. Read the summary back; never
recompute coverage by hand.

### Step 3: Gate

Run `python3 -m closed_loop trace check --requirement {id} --max-age-days {n} [--update-tracker]`.
Return `PASS` only when `gates.passed` is true and there are no validation
errors. On `FAIL`, return the exact uncovered ACs, stale/failing cases, open
issues, and guard gaps to the caller.

### Step 4: Record execution results

After a test run, import the machine-readable report instead of hand-writing
results:

```bash
# JUnit XML (pytest/jest/JUnit/Newman JUnit reporter)
python3 -m closed_loop trace collect --requirement {id} --source junit \
  --path knowledge/requirements/{id}/test-artifacts/ --strict

# Newman JSON report
python3 -m closed_loop trace collect --requirement {id} --source newman \
  --path <newman-report.json> --strict

# Browser E2E results (browser-e2e-results.yaml)
python3 -m closed_loop trace collect --requirement {id} --source browser \
  --path knowledge/requirements/{id}/browser-e2e-results.yaml --strict
```

`collect` maps each `<testcase>` to a registered L1 case by `asset.test_method`
(plus `file` when present), each Newman request to an L2 case by
`asset.request_name`, and each browser result to an L3 case by `case_id`. Unmapped/ambiguous tests are reported and, with
`--strict`, make the command fail. Then use `record-run` only for cases that
have no machine-readable report (for example manual evidence). Never
batch-write `pass` without an evidence path, and never invent a case id: the
executor must register the case first.

## Capabilities

| Capability | Route |
|---|---|
| Case schema and ID rules | `references/test-case-schema.md` |
| Coverage/gate semantics | `references/traceability-rules.md` |
| Path resolution and ownership | `references/path-resolution.md` + `references/path-defaults.yaml` |
| Validation, derivation, gating | `python3 -m closed_loop trace` |
| Result-file import (JUnit/Newman) | `python3 -m closed_loop trace collect` |
| Minimal regression selection | `python3 -m closed_loop trace select` |
| Cross-requirement metrics | `python3 -m closed_loop trace metrics` |
| Orphan and guard-gap report | `python3 -m closed_loop trace orphans` |

## Output Contract

Return one of `PASS`, `FAIL`, `BLOCKED`, or `NEEDS_USER_INPUT` plus:

```yaml
result: PASS | FAIL | BLOCKED | NEEDS_USER_INPUT
requirement_id: REQ-YYYYMMDD-NNN
definition:
  contract: sw.traceability
  version: "1.0"
summary:
  acs_total: 0
  acs_covered: 0
  cases_total: 0
  cases_passing: 0
  open_issues: 0
  guard_gaps: 0
gates:
  ac_coverage: PASS | FAIL
  execution: PASS | FAIL
  issue_closure: PASS | FAIL
  passed: true | false
artifacts:
  index: knowledge/test-cases/index.yaml
  traceability: knowledge/requirements/{id}/traceability.yaml
  report: knowledge/requirements/{id}/traceability.md
  tracker: knowledge/requirements-tracker.yaml
findings: []
next_action: "..."
```

Status semantics:

- `PASS`: schema valid and all three gates pass.
- `FAIL`: schema valid but coverage/execution/closure is incomplete; findings
  list the exact gaps.
- `BLOCKED`: tracker, requirement doc, or the script itself is unavailable.
- `NEEDS_USER_INPUT`: an AC is intentionally manual or an issue must be
  deferred with human sign-off.

## State Rules

- The Skill writes only `knowledge/test-cases/*`, the derived reports, and the
  `verification` block of the matching tracker entry.
- It never edits `requirement.md`, case assets, test code, or issue records.
- `last_run` is written only by `record-run`, which requires an evidence path.
- A case with `status != active` is excluded from coverage and execution, but
  remains in the index for history.

## Acceptance Criteria

- Every L1/L2 case lives in its own shard and validates against the schema.
- L3 cases live in `e2e-cases.yaml`; no L3 shard is accepted.
- Every declared `requirement_id` exists in the tracker; every `ac_id` exists
  in the requirement document.
- `derive` output is reproducible from sources and includes source hashes.
- `check` returns FAIL with a precise gap list whenever an AC is uncovered,
  a case is stale/failing, an issue is open, or a guard is missing.
- `record-run` rejects unknown cases and requires an evidence path for `pass`.
- Hand-written traceability matrices are never accepted as gate evidence.
