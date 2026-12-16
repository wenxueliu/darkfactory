---
name: sw-change-propagator
description: "黑灯工厂需求变更评估 Agent。Use when a requirement change needs a formal CHG: create the change request, compute its affected closure over requirement/AC/design/tasks/cases/issues, propose dispositions, validate the closure, and hand it off for human approval. [trigger: 需求变更, 变更请求, CHG, 影响分析, 变更传播, 重新规划]"
metadata:
  version: "2.0.0"
  external_dependencies:
    - name: closed_loop
      version: "0.1.0"
      type: TOOL
      required: true
      purpose: create, assess, approve, and validate CHG change requests
    - name: PyYAML
      version: ">=6.0"
      type: LIBRARY
      required: true
      purpose: read and write CHG, requirement, design, task, case, and issue records
    - name: sw-requirements-clarifier
      version: "*"
      type: SKILL
      required: false
      purpose: clarify user intent when the change alters acceptance criteria
    - name: sw-task-decomposer
      version: "*"
      type: SKILL
      required: false
      purpose: regenerate task DAG after an approved change
    - name: sw-traceability
      version: "*"
      type: SKILL
      required: false
      purpose: review case impact and traceability gaps
    - name: sw-issue-manager
      version: "*"
      type: SKILL
      required: false
      purpose: review issue impact and guard obligations
---

# 黑灯工厂需求变更评估 (sw-change-propagator)

## Overview

This Skill owns the **change request (CHG)** assessment boundary. It turns a
requirement change into an auditable `knowledge/changes/{CHG}.yaml` record,
computes the affected closure, and proposes dispositions for tasks, cases, and
issues.

It does not apply the change. A human approves the CHG; the controller/T6 then
uses `closed_loop control apply-change` and, after affected stages pass,
`closed_loop control verify-change`. The old phase-tracker change protocol is
not part of this Skill.

**Contract version:** `2.0.0`.

## Input Contract

| Input | Required | Description |
|---|---:|---|
| `project_root` | Yes | Workspace root containing `knowledge/requirements/{REQ}/requirement.yaml`. |
| `operation` | Yes | `new`, `assess`, `approve`, or `check`. |
| `requirement_id` | For `new` | Existing `REQ-*` identifier. |
| `change_id` | For `assess`/`approve`/`check` | Existing `CHG-*` identifier. |
| `change_type` | For `new` | `clarification`, `scope_change`, `design_change`, `requirement_gap`, `defect_gap`, or `environment`. |
| `change_summary` | For `new` | What changed, why it changed, and the expected outcome. |
| `evidence` | For `new` | At least one real evidence path (design, test, observation, or user decision). |
| `impact` | For `assess` | YAML file containing `affected`, `dispositions`, and optional `new_acs`/`retired_acs`. |
| `approval` | For `approve` | `approver` identity; rejection also requires a reason. |

If the change introduces a new user outcome that should be released
independently, create a new requirement through `sw-requirements-clarifier`
instead of stretching one CHG across unrelated outcomes.

## External Dependency Metadata

`closed_loop change` and PyYAML are required for an auditable CHG lifecycle.
Optional Skills must be recorded as `USED`, `SKIPPED`, or `NOT_REQUESTED` with
reason, impact, and fallback.

Fallbacks:

- missing `closed_loop` or PyYAML: return `BLOCKED`; do not create or edit CHG
  files by hand;
- missing `sw-requirements-clarifier`: preserve the CHG and return
  `NEEDS_USER_INPUT` when intent or acceptance criteria are unclear;
- missing `sw-task-decomposer`: leave task impact as a proposed closure and
  return the CHG to the controller for manual decomposition;
- missing `sw-traceability`/`sw-issue-manager`: mark the corresponding impact
  as unverified and do not claim complete closure.

## Workflow

1. Read `requirement.yaml`, the design package, tasks, test cases, issues, and
   relevant change/open-issue records.
2. If no CHG exists, create a proposed request:

   ```bash
   python3 -m closed_loop change new \
     --project-root . \
     --requirement REQ-YYYYMMDD-NNN \
     --type scope_change \
     --summary "Add authorization checks" \
     --evidence knowledge/designs/REQ-YYYYMMDD-NNN/feature-design.md \
     --ac AC-3
   ```

3. Compute the impact closure:
   - start from affected ACs and designs;
   - include every case covering those ACs;
   - include every task that produced or will consume those cases;
   - include issues whose guard or detected-by case is affected;
   - include affected services and design artifacts.
   For every affected task, case, and issue choose a disposition from the
   matrix in [references/change-propagation.md](references/change-propagation.md).
4. Write the closure to `impact.yaml` (not the CHG file directly) and merge it
   through the kernel:

   ```bash
   python3 -m closed_loop change assess \
     --project-root . \
     --change CHG-YYYYMMDD-NNN \
     --impact knowledge/changes/CHG-YYYYMMDD-NNN/impact.yaml
   ```

5. Validate the record and its closure:

   ```bash
   python3 -m closed_loop change check \
     --project-root . --change CHG-YYYYMMDD-NNN
   ```

6. Ask for explicit human approval. Record the decision:

   ```bash
   python3 -m closed_loop change approve \
     --project-root . --change CHG-YYYYMMDD-NNN \
     --by <approver> --reason "scope and impact reviewed"
   ```

   Use `--reject --reason "..."` to reject. Do not continue on a rejected CHG.

7. The controller/T6 applies an approved CHG through
   `python3 -m closed_loop control apply-change`; the scheduler starts the
   derived reruns with `python3 -m closed_loop_runtime schedule change`, and only after
   every required rerun has a succeeded run record it calls
   `python3 -m closed_loop control verify-change`. This Skill does not apply or
   verify the change itself and never marks a CHG verified.

8. If the applied change reveals new affected ACs, cases, issues, or design
   artifacts, update the CHG through another `assess` before approval or open a
   new CHG. Never edit completed task history or delete failed cases.

## Output Contract

| Output | Required |
|---|---:|
| `knowledge/changes/{CHG}.yaml` | Schema version, status, affected closure, dispositions, evidence, approvals, revision and timestamps. |
| `impact.yaml` | Reviewable `affected`/`dispositions` closure; merged into the CHG by `change assess`. |
| `status` | `NEEDS_USER_INPUT`, `READY`, or `BLOCKED`. |
| `next_action` | Exact kernel command or human decision required next. |

The Skill never writes `requirements-tracker.yaml` for a CHG. The CHG file is
the authority; `change_open` and revision changes are applied by
`control apply-change` and cleared by `control verify-change`.

## State Rules

- CHG lifecycle: `proposed → approved → applying → applied → verified`;
  `rejected` and `withdrawn` terminate the request.
- `approved` requires at least one approved decision record from a human.
- `verified` requires `verified_at` and `revision_after`.
- Every affected task, case, and issue must have a disposition before
  approval/application.
- Completed tasks are frozen; affected work gets a successor task or a
  refreshed revision. Cases are retired, never physically deleted.
- `requirement.change_open` stays true until the controller verifies every
  affected stage.
- Issues are linked to the CHG; they are not silently reopened or closed.

## Acceptance Criteria

- A new CHG contains all required schema fields and at least one real evidence
  path.
- The impact closure reaches every affected task, case, and issue from the
  affected ACs and designs.
- `change assess` rejects an impact that omits a disposition for an affected
  task, case, or issue.
- `change approve` succeeds only for a validated, complete closure and records
  the approver and decision; rejection records a reason.
- No phase-tracker files are mutated by this Skill.
- Apply and verify are performed only through `control apply-change` and
  `control verify-change`, with an approved CHG.
