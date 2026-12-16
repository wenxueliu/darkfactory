# Change request (CHG) and impact closure reference

## Authority

The authoritative record is `knowledge/changes/{CHG}.yaml`. The impact closure
and all deterministic checks are handled by `closed_loop change`; applying and
verifying are handled by `closed_loop control`.

## CHG structure

```yaml
schema_version: 1
id: CHG-20261216-001
requirement_id: REQ-20261213-001
type: scope_change              # clarification | scope_change | design_change |
                                # requirement_gap | defect_gap | environment
status: proposed                # proposed | approved | applying | applied |
                                # verified | rejected | withdrawn
revision_before: 2
detected_in: T2_develop
summary: Add an authorization boundary for the coupon endpoint
evidence:
  - path: knowledge/designs/REQ-20261213-001/feature-design.md
ownership:
  creator: {kind: agent, id: sw-change-propagator}
  owner: {kind: human, id: product-owner}
  executor: {kind: agent, id: sw-change-propagator}
workload: {estimate_hours: 2}
affected:
  acs: [AC-3]
  designs: [knowledge/designs/REQ-20261213-001/feature-design.md]
  tasks: [TASK-REQ-20261213-001-002]
  cases: [TC-REQ-20261213-001-L2-003]
  issues: []
  services: [order-service]
dispositions:
  - entity_type: task
    entity_id: TASK-REQ-20261213-001-002
    action: refresh
    status: pending
    sequence: 1
  - entity_type: case
    entity_id: TC-REQ-20261213-001-L2-003
    action: refresh
    status: pending
    sequence: 2
```

## Impact closure

Start from changed ACs and design artifacts and follow the graph:

```text
AC -> cases -> tasks -> issues
     |          |         |
     +-- designs -- services
```

- An affected AC must exist in `requirement.yml` (or be declared in
  `new_acs`).
- Affected tasks, cases, and issues must exist for the same requirement.
- Every affected task, case, and issue must have at least one disposition in
  `assess`; `approve` and `check` validate this closure.
- Affected designs/services are recorded as strings and reviewed by the
  design/change owner.
- Use the impact file, not a hand edit of the CHG; `change assess` validates
  references and the disposition matrix before writing.

## Disposition matrix

| Entity | Allowed action | Meaning |
|---|---|---|
| task | `freeze` | completed task stays untouched; audit only |
| task | `pause` | running or ready task is paused |
| task | `invalidate` | output no longer valid; task is paused/invalidated |
| task | `refresh` | task stays in place, revision increments |
| task | `supersede` | task is replaced by a successor task |
| task | `cancel` | task is no longer needed |
| case | `refresh` | mark stale and increment revision; rerun later |
| case | `retire` | AC removed; flag retired with reason, never delete |
| case | `invalidate` / `supersede` | mark stale and invalidated |
| issue | any allowed action | link the issue to the CHG; do not silently close |
| design | any allowed informational action | design owner updates the artifact |
| requirement | any allowed informational action | requirement revision is applied by control |

## Commands

```bash
# Create a proposed CHG
python3 -m closed_loop change new \
  --project-root . --requirement REQ-... --type scope_change \
  --summary "..." --evidence knowledge/... --ac AC-3

# Merge the reviewed impact closure
python3 -m closed_loop change assess \
  --project-root . --change CHG-... --impact knowledge/changes/CHG-.../impact.yaml

# Validate structure and closure
python3 -m closed_loop change check --project-root . --change CHG-...

# Record the human decision
python3 -m closed_loop change approve \
  --project-root . --change CHG-... --by <approver> --reason "..."

# Apply and verify are controller/T6 commands
python3 -m closed_loop control apply-change \
  --project-root . --change CHG-... --instance INST-CHANGE-...
# Start the reruns derived from affected entities and dispositions
python3 -m closed_loop_runtime schedule change \
  --project-root . --change CHG-... --engine dsh \
  --engine-command '<host-bridge-command>'
# Verify only after every required rerun has a succeeded run record
python3 -m closed_loop control verify-change \
  --project-root . --change CHG-... --instance INST-CHANGE-...
```

## Impact file

The `assess` input is a YAML mapping with these optional keys:

```yaml
affected:
  acs: [AC-3]
  designs: []
  tasks: [TASK-...]
  cases: [TC-...]
  issues: []
  services: [order-service]
dispositions:
  - entity_type: task
    entity_id: TASK-...
    action: refresh
    reason: "authorization boundary changed"
new_acs:
  - id: AC-4
    text: "Unauthorized coupon creation is rejected"
    priority: P1
    layers: [L1_UT, L2_API]
retired_acs: []
```

`new_acs` entries must not already exist in the requirement; `retired_acs`
entries must exist in the current requirement or in `new_acs`. Cases are
retired with a reason; requirements and completed tasks are never deleted.

## Lifecycle rules

- `proposed`: created with evidence and initial affected hints.
- `approved`: human recorded an approval after complete closure validation.
- `applying`: `control apply-change` is processing dispositions.
- `applied`: revision and dispositions are written; affected stages must rerun.
- `verified`: all affected stage gates are fresh and `change_open` is cleared.
- `rejected`/`withdrawn`: terminal; no apply.
- The old phase-tracker `change plan`/`change apply` commands and
  `change-propagation.yaml` packet layout are not part of this model.
