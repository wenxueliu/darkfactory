# Installing Harness Multi-Agent System for DeepSeek Harness (DSH)

> **New here?** See [README.md](../README.md#deepseek-harness-dsh) for the quick install. This is the detailed DSH installation and configuration guide.

Complete guide for using Harness with DeepSeek Harness (DSH).

## How DSH finds skills

DSH merges several skill roots by priority. Each skill is a directory
containing `SKILL.md` plus optional `references/`, `scripts/`, and assets:

| Priority | Source | Root |
|---:|---|---|
| 100 | project | `<projectRoot>/.dsh/skills` |
| 200 | project | `<projectRoot>/.agents/skills` |
| 300 | custom | configured `customSkillDirs` |
| 400 | user | `~/.dsh/skills` |
| 500 | user | `~/.agents/skills` |

`<projectRoot>` is the nearest ancestor directory containing `.git`. A skill
name must be kebab-case; the catalog shows only `name` and `description`, and
the full body loads when the model calls the `skill` tool.

**Harness installs into `.agents/skills/`** and does not create a second copy
under `.dsh/skills/`. The `.agents` root is shared with Codex, so one installed
copy serves both platforms and neither drifts from the other. The `.dsh` roots
remain available if a project deliberately prefers DSH-native placement — that
is a manual choice, not something this installer does.

## Installation

### Package-based installation

Install skills into a project from a verified package:

```bash
python /path/to/harness/services/multiagents/package.py install \
  --source /srv/harness-packages \
  --target /path/to/project \
  --scope project \
  --platform dsh
```

The installer verifies the manifest and checksums, installs the kernel wheels,
copies the selected skill adapters into `.agents/skills/`, and records the
package and adapter list in `.harness/installation.json`. By default the
selected set is the adapters bound by `pipeline/bindings.yaml` plus bootstrap
skills.
See [package lifecycle](package-lifecycle.md).

### Source checkout installation

```bash
# Project-local
python install.py --target /path/to/project --dsh

# User-wide (~/.agents/skills)
python install.py --user --dsh

# DSH alongside Claude Code and Codex; the skill copy is shared with Codex
python install.py --target /path/to/project --claude --codex --dsh
```

`--dsh` selects the shared `.agents/skills` root and skips Codex hook
configuration, so a DSH-only project has no `.codex/` directory. Adding
`--codex` installs the skills once and writes the Codex hooks on top. Use
`--all-skills` for every skill directory or `--adapters` to choose an explicit
set.

### Manual installation

Copy the skill directories into the shared root:

```bash
mkdir -p /path/to/project/.agents/skills
cp -R /path/to/harness/services/multiagents/skills/* /path/to/project/.agents/skills/
```

Symlinking the whole `skills/` directory as one entry does not work: DSH reads
direct children as skill packages (`<name>/SKILL.md`), and nested recursion is
not supported.

## What is and is not installed

| Component | DSH |
|---|---|
| Skills (`skills/*/SKILL.md` + `references/`, `scripts/`) | Installed into `.agents/skills/` |
| Agent prompt templates (`agents/*.md`) | Not installed — DSH subagents are prompt/preset composed |
| Claude Code / Codex hook files | Not installed — DSH has no hook config file |
| Workspace instructions | `AGENTS.md` — keep it at the project root |

DSH has no hook-file mechanism equivalent to Claude Code's `settings.json` or
Codex's `hooks.json`, so the write-safety, delegation-reminder, and
rules-injection hooks do not run. Their rules are still binding because
`AGENTS.md` is loaded as workspace instructions — see the Agent Behavior Rules
section there.

For named-agent dispatch (reviewers, TDD agent, worktree controller), read the
matching `agents/<name>.md` template and pass it to the `subagent` tool. The
full mapping is in
[`skills/using-harness/references/dsh-tools.md`](../skills/using-harness/references/dsh-tools.md).

## Usage

### Finding skills

The session catalog lists every model-invocable skill by name and description.
List them by asking:

```text
List the Harness skills available in this session.
```

### Loading a skill

```text
Use the skill tool to load sw-controller.
```

Or reference a skill by name in a request. The agent must load a skill before
following it; reading `SKILL.md` directly is not the contract.

### Starting a development workflow

```text
Load sw-controller and start a new requirement.
```

The controller walks through ideation → design → decomposition → execution →
delivery with its gates.

### Running code reviews

```text
Load the three reviewers and review the current diff:
sw-reviewer-logic, sw-reviewer-security, sw-reviewer-performance.
```

On DSH these are three `subagent` calls, run in parallel from one message.

## Verification

After installation:

1. `.agents/skills/sw-controller/SKILL.md` exists in the target project.
2. The session catalog lists `sw-controller` and `sw-tdd-agent`.
3. `skill sw-controller` returns the full instructions.
4. `.harness/installation.json` records `"platforms": ["dsh"]` when installed
   from a package.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Skills missing from the catalog | Wrong root or nested directory | Confirm `<projectRoot>/.agents/skills/<name>/SKILL.md` |
| A skill is silently ignored | Invalid frontmatter or non-kebab-case `name` | `name` and `description` are required; `name` must be kebab-case |
| Editing a skill has no effect | Stale catalog | DSH watches the roots; re-open the session if the catalog does not refresh |
| Agent references "the Agent tool" | Platform-neutral wording | Use `subagent` — see `references/dsh-tools.md` |

## Related

- [Multi-platform skill design](multi-platform.md)
- [Package lifecycle](package-lifecycle.md)
- DSH documentation: the `dsh-doc` skill in your DSH installation
