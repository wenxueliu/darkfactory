---
name: sw-issue-manager
description: "黑灯工厂缺陷生命周期 Agent。Use when a defect escapes iteration testing or production, when a failing case must become a tracked issue, or when an issue needs root cause, fix evidence, a guard case, and closure. [trigger: 缺陷, 问题单, 漏测, 逃逸缺陷, issue, defect, bug, guard, 回归看护, 闭环]"
metadata:
  version: "1.0.0"
  external_dependencies:
    - name: closed_loop
      version: "0.1.0"
      type: TOOL
      required: true
      purpose: manage issue state transitions, guard binding, and derived index
    - name: guard_proof.py
      version: "1.0.0"
      type: TOOL
      required: false
      purpose: auto-capture fails_before/passes_after evidence in detached worktrees
    - name: PyYAML
      version: ">=6.0"
      type: LIBRARY
      required: true
      purpose: read and write issue records, tracker, and derived index
    - name: sw-traceability
      version: "*"
      type: SKILL
      required: false
      purpose: validate guard cases and evaluate requirement coverage gates
    - name: sw-systematic-debugging
      version: "*"
      type: SKILL
      required: false
      purpose: build the deterministic feedback loop and confirm root cause
    - name: sw-knowledge-agent
      version: "*"
      type: SKILL
      required: false
      purpose: query prior failures before triage and write the closing lesson
    - name: sw-controller
      version: "*"
      type: SKILL
      required: false
      purpose: route failing tests and escaped defects into this Skill
---

# 黑灯工厂缺陷管理 (sw-issue-manager)

## Overview

This Skill owns the **defect lifecycle**: intake, escape attribution, root
cause, fix verification, guard binding, and guarded closure. It turns a
failure (from a test run, iteration testing, review, or production) into a
tracked record with a stable id, a fingerprint, an owner service, and a
requirement/AC link.

**Mission:** every fixed defect leaves behind a guard case that fails before
the fix and passes after it, and a requirement that knows about it.

**Contract version:** `1.0.0`.

## Identity and Principles

- **No issue, no fix** — an escaped defect is recorded before code changes;
  the record is the unit of work, not a chat message.
- **Escape attribution first** — `escaped_from` states which layer should
  have caught it; the guard must be added at the lowest layer that can.
- **Independent session** — fixing runs in a fresh session with only
  `session-context.md` as input, so it cannot rely on the reporting session.
- **Guard proof, not guard claim** — `fails_before` and `passes_after` are
  evidence paths that must exist; a green test alone is not proof.
- **One issue, one guard minimum** — closure requires at least one bound case
  and a knowledge entry.
- **Recurrence escalates** — the same fingerprint twice means a design or
  knowledge problem, not another patch.

## Lifecycle

```text
reported → triaged → rca_confirmed → fix_verified → guard_bound → closed
     │          │             │              │
     ├─ duplicate               └─ deferred (human approval)
     └─ wontfix (human approval)
```

| Transition | Command | Required evidence |
|---|---|---|
| `reported` | `closed_loop issue new` | title, requirement, service, severity, source; optional detected case and evidence |
| `triaged` | `closed_loop issue triage` | `escaped_from`, `root_cause_class`, fingerprint (supplied or computed) |
| `rca_confirmed` | `closed_loop issue rca` | root-cause summary + evidence file |
| `fix_verified` | `closed_loop issue fix` | commit, summary, verification evidence file |
| `guard_bound` | `closed_loop issue guard` | active guard case in the same requirement + `fails_before` + `passes_after` |
| `closed` | `closed_loop issue close` | guard case has a passing run with evidence + knowledge entry |
| `duplicate` | `closed_loop issue duplicate` | existing target issue |
| `deferred` / `wontfix` | `closed_loop issue defer` / `wontfix` | reason + human approver |

`closed_loop issue check` re-validates every record and is blocking in delivery.

## Escape Attribution

| `escaped_from` | Meaning | Guard goes to |
|---|---|---|
| `design` | AC/design never described the behavior | AC update + case at the design's layer |
| `L1_UT` | Logic bug that unit tests missed | L1 |
| `L2_API` | Contract/validation/authorization missed | L2 |
| `L3_UI` | Journey/state/UI behavior missed | L3 |
| `none` | Not a test gap (e.g. environment drift) | No guard; record why |

If no AC covers the violated behavior, the requirement is incomplete: open a
CHG via `sw-change-propagator` and get it approved/applied before binding the
guard. An issue must never be "closed" by editing the AC to match the bug.

## Independent Session

The fixing session receives exactly one file:
`knowledge/issues/{issue_id}/session-context.md`. It contains identity,
symptom and evidence paths, the deterministic feedback loop, boundaries, the
definition of done, and the forbidden actions. It is generated and refreshed
by `closed_loop issue new`, every transition, and `closed_loop issue handoff`.

The controller enters the fixing session with `/sw-issue {issue_id}`; the skill
must not re-explain the defect from chat history. A session that cannot
reproduce the failure returns `BLOCKED` and records why, rather than guessing.

## Input Contract

| Input | Required | Description |
|---|---:|---|
| `operation` | Yes | `new`, `triage`, `rca`, `fix`, `guard`, `close`, `duplicate`, `defer`, `wontfix`, `handoff`, `status`, `list`, `check`, or `index`. |
| `project_root` | No | Workspace root; defaults to the current workspace. |
| `requirement_id` | For `new` | Existing requirement in the tracker. |
| `service_id` | For `new` | Owning service (from `knowledge/service-registry.yaml` when available). |
| `severity` | For `new` | `P0`–`P3`; P0/P1 block delivery. |
| `source` | For `new` | `iteration-test`, `production`, `review`, `monitoring`, `user-report`, or `design`. |
| `ac_ids` | No | Violated ACs; must exist in `requirement.md`. |
| `detected_case` | No | Case that exposed the defect; must exist in the case registry. |
| `escaped_from` | For `triage` | `none`, `design`, `L1_UT`, `L2_API`, or `L3_UI`. |
| `paths` | No | Semantic path overrides per `references/path-defaults.yaml`. |

## External Dependency Metadata

`closed_loop issue` and PyYAML are required. Optional Skills must be recorded as
`USED`, `SKIPPED`, or `NOT_REQUESTED` with reason, impact, and fallback.

Fallbacks:

- `closed_loop issue` missing or PyYAML unavailable → `BLOCKED`; never hand-edit the
  tracker or invent an index;
- `sw-traceability` unavailable → validate the guard case by reading the
  shard/E2E document directly, and mark coverage as `NOT_CHECKED`;
- `sw-systematic-debugging` unavailable → require the fixing session to state
  its feedback loop in `rca.evidence` before proceeding;
- `sw-knowledge-agent` unavailable → write the closing lesson as a file and
  record the entry path manually;
- `sw-controller` unavailable → return the exact `next_action` for a human to
  start the fixing session.

## On Activation

### Step 0: Resolve paths and load the record

Load `references/path-defaults.yaml` and `references/path-resolution.md`.
For an existing issue, read `issue.yaml` and its `session-context.md`; never
operate from memory or chat.

### Step 1: Intake (new)

Query the knowledge base for the same service and failure signature before
filing (see `sw-knowledge-agent`). Run `closed_loop issue new` with the requirement,
service, severity, source, detected case, and evidence. The command returns
the issue id and creates the record, handoff, and evidence directory.

### Step 2: Triage

Run `closed_loop issue triage` with `escaped_from` and `root_cause_class`. The command
computes a fingerprint and flags recurrence. Do not triage before the failure
is reproducible; irreproducible defects are recorded as `reported` with the
missing evidence listed.

### Step 3: Hand off

Start the independent session with `/sw-issue {issue_id}`. The session must
build the feedback loop, confirm root cause (`rca`), apply the minimal fix
(`fix`), and add the guard (`guard`).

### Step 4: Guard

Choose the lowest layer that can catch the defect. The guard case must be
`active`, belong to the same requirement, and have both proofs:

- `fails_before`: run the new case against the pre-fix commit/worktree and
  capture the failure;
- `passes_after`: run it after the fix and capture the pass.

For L1/L2 cases, prefer the automated capture:

```bash
python guard_proof.py --issue {issue_id} --case {case_id} \
  --fix-commit {sha} --test-command "python -m pytest {file}::{method} -q" \
  [--require-failure-pattern "AssertionError"] --json
# verified=true → guard_proof.fails_before / passes_after are ready
python3 -m closed_loop issue guard --id {issue_id} --case {case_id} --proof-json {proof.json}
```

`guard_proof.py` creates detached worktrees under `.worktree/`, runs the case on
the parent commit (test materialized from the fix commit) and on the fix commit,
writes both logs into `knowledge/issues/{id}/evidence/`, and cleans up. L3/UI
guards cannot be auto-proven; attach the WebBridge evidence manually.

Record the guard's passing run first (`closed_loop trace record-run` or `collect`), then
`closed_loop issue close` with the knowledge entry. `close` refuses a guard whose
`last_run.result` is not `pass` or has no evidence path.

### Step 5: Close and report

`closed_loop issue check` must pass. Report the issue id, fingerprint, escape layer,
guard case, and the requirement it reopens or covers.

## Capabilities

| Capability | Route |
|---|---|
| Lifecycle commands | `python3 -m closed_loop issue` |
| Automatic guard proof | `scripts/guard_proof.py` |
| Issue schema and states | `references/issue-schema.md` |
| Guard policy and proof rules | `references/guard-policy.md` |
| Independent-session handoff | `references/session-context-template.md` |
| Path resolution | `references/path-defaults.yaml` + `references/path-resolution.md` |
| Coverage/closure gate | `sw-traceability` |

## Output Contract

Return `DONE`, `BLOCKED`, `NEEDS_USER_INPUT`, or `INVALID_TRANSITION` plus:

```yaml
result: DONE | BLOCKED | NEEDS_USER_INPUT | INVALID_TRANSITION
issue_id: ISS-YYYYMMDD-NNN
requirement_id: REQ-YYYYMMDD-NNN
status: reported | triaged | rca_confirmed | fix_verified | guard_bound | closed
severity: P0 | P1 | P2 | P3
escaped_from: none | design | L1_UT | L2_API | L3_UI
fingerprint: "..."
guards: []
guard_proof:
  fails_before: "..."
  passes_after: "..."
artifacts:
  record: knowledge/issues/{id}/issue.yaml
  handoff: knowledge/issues/{id}/session-context.md
  report: knowledge/issues/{id}/issue.md
  index: knowledge/issues/index.yaml
external_capabilities: []
next_action: "..."
```

## State Rules

- Only `closed_loop issue` writes `issue.yaml`, `index.yaml`, and the tracker's
  `verification.open_issues`; never hand-edit them.
- `issue.md` and `session-context.md` are regenerated on every transition.
- `guard` is the only command that binds a case's `guards` list.
- `closed` requires `guards`, `guard_proof`, and `knowledge_entry`.
- `deferred` and `wontfix` require a human approver; they still count as open
  for delivery unless explicitly accepted in the gate output.
- Deleting an issue directory is forbidden; use `duplicate` or `wontfix`.

## Acceptance Criteria

- Every issue has a stable id, requirement, service, severity, source, and
  creation timestamp.
- Status transitions only follow the documented graph; illegal transitions
  return `INVALID_TRANSITION`.
- `triaged` always carries `escaped_from`, `root_cause_class`, and a
  fingerprint; a repeated fingerprint sets `recurrence_of`.
- `guard_bound` requires an active case in the same requirement and two
  existing evidence files.
- `closed` requires a guard and a knowledge entry.
- `check` fails on any record that violates these rules, including deleted
  evidence files (`rca.evidence`, `fix.evidence`, `guard_proof.*`,
  `knowledge_entry`) and a closed guard without a passing run.
- The delivery gate refuses to pass while `check` fails.
