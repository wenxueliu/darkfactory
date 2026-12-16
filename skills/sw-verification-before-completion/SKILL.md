---
name: sw-verification-before-completion
description: "完成前验证。Use when about to claim work is complete, fixed, or passing — before committing, creating PRs, or marking tasks DONE. Requires running verification commands and confirming output before making any success claims. Evidence before assertions, always. [trigger: 验证, verification, 完成, complete, done, fixed, passing, 提交, commit, PR]"
metadata:
  version: "2.0.0"
  external_dependencies:
    - name: sw-lint-checker
      version: "*"
      type: SKILL
      required: false
      purpose: optional language-specific lint evidence
---

# 完成前验证 (sw-verification-before-completion)

## Overview

Claiming work is complete without verification is dishonesty, not efficiency.

**Core principle:** Evidence before claims, always.

**Violating the letter of this rule is violating the spirit of this rule.**

## The Iron Law

```
NO COMPLETION CLAIMS WITHOUT FRESH VERIFICATION EVIDENCE
```

If you haven't run the verification command in THIS message, you cannot claim it passes.

## When to Use

**ALWAYS before:**
- Claiming a task is DONE (status transition to DONE in Consul KV)
- Marking a bug as fixed
- Saying tests pass
- Committing code
- Creating a PR
- Moving to the next task in a workflow
- Reporting a worktree-controller status as DONE to sw-controller
- Any positive statement about work state

## The Gate Function

```
BEFORE claiming any status or expressing satisfaction:

1. IDENTIFY: What command proves this claim?
2. RUN: Execute the FULL command (fresh, complete)
3. READ: Full output, check exit code, count failures
4. VERIFY: Does output confirm the claim?
   - If NO: State actual status with evidence
   - If YES: State claim WITH evidence
5. ONLY THEN: Make the claim

Skip any step = lying, not verifying
```

## Common Claims and What Verifies Them

| Claim | Requires | Not Sufficient |
|-------|----------|----------------|
| Tests pass | `pytest` output: 0 failed | Previous run, "should pass", code review |
| Linter clean | `ruff check .` (Python) / `eslint .` (JS) / `golangci-lint run ./...` (Go) — language-specific tool output: 0 errors. Delegate to sw-lint-checker for automatic language detection and multi-tool execution. | Partial check, extrapolation |
| Build succeeds | Build command: exit 0 | Linter passing, "logs look good" |
| Bug fixed | Test the original symptom: passes | Code changed, assumed fixed |
| TDD cycle done | RED→GREEN→REFACTOR trace: all three verified | "I wrote a test" without seeing RED |
| Task DONE | All gates passed, all reviewers approved, tests green | Agent reports "success" |
| Review complete | Review file written to `reviews/` directory | "I reviewed it in my head" |
| Delivery ready | Delivery checklist all ✅, acceptance gates passed | "Looks good" |
| Worktree clean | `git status --porcelain` empty | "I think I staged everything" |

## Harness-Specific Verification

### Task Completion (in-repo)

The stage-bridge helper scripts referenced by older versions of this skill
(control check, context read, step log, task completion) are not shipped in
this repo. They belong to an external deployment and must not be assumed.
Verify with commands that exist:

```bash
git diff --stat                          # What actually changed
git status --porcelain                   # Worktree cleanliness
python -m pytest -q                      # Fresh test evidence (0 failures)
```

Then load the owning skills and run their checks: `sw-traceability` (its
`check` command for the requirement), `sw-issue-manager` (its `check` command),
and `works` (its `check` command). Never copy another skill's script by path —
the installed layout differs per platform. If a stage-bridge deployment is
present, its completion command is an *additional* step, never a substitute for
the evidence above.

### Worktree Controller Status Report

```
Before reporting DONE to sw-controller:
✅ All TDD cycles: RED→GREEN→REFACTOR verified for each cycle
✅ All reviews: output files written to reviews/ for logic, security, performance
✅ All P0/P1/P2 issues: resolved and verified
✅ Tests: pytest output shows 0 failures
✅ Git: all changes committed, feature branch clean
```

### Code Review Completion

```
Before claiming review complete:
✅ Review file written: knowledge/reviews/{task_id}-{type}.md
✅ Review contains: specific file:line references, severity ratings, fix recommendations
✅ Review covers: full diff, not just changed files
```

### Bug Fix Verification

```
Before claiming "fixed":
1. Reproduce original bug with original steps → confirm it WAS happening
2. Apply fix
3. Reproduce original bug with original steps → confirm it NO LONGER happens
4. Run full test suite → confirm no regressions
5. Claim: "Bug fixed. Reproduction steps [X] now pass. Full suite: [N/N] tests pass."
```

## Red Flags — STOP

If you catch yourself:
- Using "should", "probably", "seems to"
- Expressing satisfaction before verification ("Great!", "Done!", "Perfect!")
- About to commit/push without running tests
- Trusting subagent reports without independent verification
- Relying on partial verification
- Thinking "just this once"
- Tired and wanting work over
- **ANY wording implying success without having run verification**

STOP. Identify the verification command. Run it. THEN make the claim.

## Rationalization Prevention

| Excuse | Reality |
|--------|---------|
| "Tests should pass" | RUN the tests. Should ≠ does. |
| "I'm confident" | Confidence ≠ evidence. RUN the command. |
| "Just this once" | No exceptions. The iron law is absolute. |
| "Linter passed" | Linter ≠ compiler ≠ tests. Each checks different things. |
| "Previous run was green" | Code may have changed. Fresh run always. |
| "Agent said success" | Verify independently. Subagents can be wrong. |
| "I'm tired" | Exhaustion ≠ excuse. Verification protects tired humans from bad code. |
| "Partial check is enough" | Partial proves nothing. Run the full command. |
| "Different words so rule doesn't apply" | Spirit over letter. Any success-implying language triggers this rule. |

## Key Patterns

**Tests:**
```
✅ [Run pytest] [See: 34/34 pass, 0 failed] "All 34 tests pass"
❌ "Should pass now" / "Looks correct" / "Added tests for it"
```

**Bug fix:**
```
✅ [Run reproduction steps] [Bug no longer reproduces] [Run full suite: 34/34 pass]
   "Bug fixed. Reproduction confirmed. No regressions."
❌ "Changed the code, should be fixed"
```

**TDD regression test (RED-GREEN):**
```
✅ Write test → Run (RED: test fails) → Implement fix → Run (GREEN: test passes)
   → Revert fix → Run (RED: test fails again) → Restore fix → Run (GREEN)
❌ "I've written a test for the bug" (without verifying RED-GREEN-RED-GREEN)
```

**Task DONE:**
```
✅ All 3 reviews written to disk and checked → pytest: 0 failures → git status: clean
   → sw-traceability check + sw-issue-manager check pass → "Task marked DONE"
❌ "Reviews done, tests passing" (without checking review files or running tests)
```

## Why This Matters

- "I don't believe you" — trust broken, and trust is the foundation of human-AI collaboration
- Undefined functions shipped — would crash in production
- Missing requirements shipped — incomplete features reach users
- Time wasted on false completion → redirect → rework → costs compound
- In Harness: a task falsely marked DONE cascades — Aggregator activates downstream tasks that depend on broken code, creating a chain reaction of failures

## Integration with Harness System

**With sw-systematic-debugging:**
- After applying a fix (Phase 4), run verification-before-completion BEFORE claiming the bug is fixed
- The debugging skill's Phase 4, Step 3 ("Verify Fix") is the trigger point

**With sw-tdd-agent:**
- After each RED→GREEN→REFACTOR cycle, verify before committing
- After all TDD cycles complete, verify full test suite before reporting DONE

**With sw-worktree-controller:**
- Before reporting DONE/DONE_WITH_CONCERNS to sw-controller, verify all gates
- Verify review files exist on disk, not just "review completed" claims

**With sw-controller:**
- Before advancing to the next phase, verify current phase gates
- Before declaring delivery ready, run the delivery acceptance checklist

**With an external stage-bridge (optional):**
- If the deployment defines its own completion/feedback commands, run this
  skill's verification first; the bridge call is never the evidence itself
- Do not reference bridge scripts that are absent from the workspace

## On Activation

When invoked for verification:
1. Identify what claim is about to be made
2. Determine the verification command(s) for that claim
3. Run the command(s) — fresh, complete output
4. Read and analyze the output
5. State the verified result with evidence
6. Only then proceed with the claim/action

Never skip step 3. Never assume step 4's result before seeing it.

## Input Contract

| Input | Required | Description |
|---|---:|---|
| `claim` | Yes | 即将对外声明的完成、修复、通过或可提交结论。 |
| `scope` | Yes | 变更文件、任务、需求和阶段边界。 |
| `commands` | No | 用户/项目指定的验证命令；否则按 claim 推导。 |
| `project_root` | No | 验证根目录。 |

## External Dependency Metadata

`sw-lint-checker` 是可选依赖。不可用时直接执行适用的本地 lint 命令并标记覆盖范围；任何无法验证的声明都不能返回 PASS。

## Output Contract

返回 `VERIFIED`、`NOT_VERIFIED` 或 `BLOCKED`，包含 claim、实际命令、完整退出码、关键输出摘要、证据时间、未覆盖风险和允许的下一步。不得把旧日志或 Agent 自报当作证据。

## Acceptance Criteria

- 验证命令在当前状态新鲜执行，且覆盖声明的完整范围。
- 退出码、失败数和关键输出均被读取并与 claim 对照。
- 失败、工具缺失或范围不足时明确返回非 PASS。
- 只有 `VERIFIED` 才允许 Controller、提交或交付流程继续。
