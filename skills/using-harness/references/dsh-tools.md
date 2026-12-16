# DeepSeek Harness (DSH) Tool Mapping

Harness skills describe intent in platform-neutral language. On DSH, map each
intent to the native tool below.

## Core tool mapping

| Skill references | DSH equivalent |
|-----------------|----------------|
| Invoke a skill (`Skill` tool) | `skill({ name })` — the catalog lists `name` + `description`; loading returns the body |
| Read, Write, Edit (file ops) | `read`, `write`, `edit` |
| Bash (run commands) | `bash` |
| Grep, Glob | `grep`, `glob` |
| Task tracking (TodoWrite) | `todo_write` |
| Subagent delegation (dispatch to another agent) | `subagent` — a separate agent with its own context |
| Delegation that must see this conversation | `subagent_fork` — inherits all completed turns |
| Multiple parallel dispatches | Several `subagent` calls in one message |
| Wait for subagent result | The completion notice arrives on its own; use `wait_agent` only when genuinely blocked |
| Follow up with a running subagent | `send_message({ agent, message })` |
| Ask the user a question | `ask_user_question` |
| Multi-step deterministic fan-out | `workflow` — orchestration script executed by the Host |
| Long-running objective | `create_goal` / `update_goal` |
| Schedule recurring work | `schedule_create` / `schedule_edit` |

DSH also exposes web and repository tools (`web_search`, `web_fetch`,
`omnihub_search`, `omnihub_read`, `remote_*`). Use them where a skill says
"research externally" or "read a GitHub issue"; they are not part of the
Harness contract and do not need to be simulated.

## Named agent dispatch

Harness skills reference named agents (`sw-reviewer-logic`, `sw-tdd-agent`,
`sw-worktree-controller`, ...). DSH has no named-agent registry: `subagent`
accepts a `name` label, `cwd`, and a free-form `prompt`. Dispatch a named agent
like this:

1. Read `agents/<agent-name>.md` from the installed workspace (or the skill's
   `references/` directory).
2. Fill the task placeholders (`{TASK_NAME}`, `{REQ_ID}`, `{REPO_PATH}`, ...).
3. Call `subagent` with `name: "<agent-name>"`, the task description, and the
   filled template as the prompt.
4. Keep `cwd` at the worktree or service repository the task belongs to.

| Skill instruction | DSH equivalent |
|---|---|
| "Dispatch sw-reviewer-logic" | `subagent(name="sw-reviewer-logic", prompt=<filled template>, cwd=<worktree>)` |
| "Run the three reviewers in parallel" | Three `subagent` calls in one message |
| "Delegate to sw-worktree-controller" | `subagent(name="sw-worktree-controller", prompt=<filled template>)` |
| "Explore the codebase with sw-codebase-explorer" | `subagent(name="sw-codebase-explorer", ...)` |

Put the role and the workflow state at the top of the prompt. A DSH subagent
sees only the prompt it is given, the working directory, and the project
instruction files — never this conversation unless you use `subagent_fork`.

## Skill discovery and installation

DSH scans these roots, highest priority first:

| Rank | Source | Root |
|---:|---|---|
| 100 | project | `<projectRoot>/.dsh/skills` |
| 200 | project | `<projectRoot>/.agents/skills` |
| 400 | user | `~/.dsh/skills` |
| 500 | user | `~/.agents/skills` |

`<projectRoot>` is the nearest ancestor containing `.git`. Harness installs into
the shared `.agents/skills` root, not into the DSH-native `.dsh/skills` root:
`python install.py --dsh` (project) or `python install.py --user --dsh`
(user-wide). Both copy each skill directory verbatim, so `references/` and
`scripts/` resolve relatively at load time.

Because `.agents/skills` is the Codex root too, one installed copy serves both
platforms and an existing Codex install is already visible to DSH. `--dsh`
differs from `--codex` only in skipping Codex hook configuration; passing both
installs the skills once and adds the hooks.

## What is not installed for DSH

- **Hooks.** The Claude Code/Codex hook files enforce write safety, delegation
  reminders, and rules injection. DSH has no equivalent hook file; the rules
  still apply because `AGENTS.md` is loaded as workspace instructions.
- **`agents/*.md` templates.** DSH subagents are composed from prompts and
  presets, not Markdown agent files. Read the template and pass it to
  `subagent` as described above.

## Environment notes

- DSH file tools are sandboxed by the session's file policy, not by an
  OS-level worktree sandbox. Worktree creation and branch finishing behave like
  a normal local checkout.
- `bash` runs `bash -c` in a fresh shell per call and reports the exit code;
  check it before claiming success, exactly as the verification skills demand.
- The model catalog is a `<system-reminder>` listing only skill names and
  descriptions. Load a skill with `skill` before following it — never `read`
  its `SKILL.md` to "peek".
