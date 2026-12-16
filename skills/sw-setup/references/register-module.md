# RegisterModule: 注册模块能力

This reference describes how a Harness installation becomes discoverable. There
is no BMAD `module-help.csv` and no separate help registry in this repo — those
were removed with the BMAD scaffold. Do not create or append to
`_context/module-help.csv`.

## What "registered" means

A skill is registered when the selected platform root contains its directory
with a valid `SKILL.md`:

| Platform | Root |
|---|---|
| Claude Code | `.claude/skills/<name>/SKILL.md` (or user `~/.claude/skills/`) |
| Codex | `.agents/skills/<name>/SKILL.md` (or user `~/.agents/skills/`) |
| DSH | `.agents/skills/<name>/SKILL.md` (shared with Codex; user `~/.agents/skills/`) |
| OpenCode | `.opencode/skills/<name>/SKILL.md` via the plugin |

The authoritative install record is `{project-root}/.harness/installation.json`:

```json
{
  "package": "harness-multiagents",
  "version": "2.0.0",
  "scope": "project",
  "platforms": ["claude", "dsh"],
  "adapters": ["sw-controller", "sw-setup", "sw-tdd-agent"],
  "installed_at": "2026-01-01T00:00:00+00:00"
}
```

## Verify

Run these checks and report their literal results; do not claim success from
directory existence alone:

1. Count installed skills per platform root and compare against
   `installation.json` `adapters` (the source tree has 49 skills, but an install
   only copies the selected set).
2. Confirm the selected entrypoint skills exist. With the default selection that
   includes `sw-controller`, `sw-tdd-agent`, `sw-reviewer-logic`,
   `sw-worktree-controller`, plus `sw-setup`, `sw-knowledge-agent`, and
   `using-harness`.
3. Confirm every installed `SKILL.md` has frontmatter with a kebab-case `name`
   and a non-empty `description`.
4. Confirm `.harness/installation.json` lists exactly the platforms and adapters
   requested.

```bash
python - <<'PY'
import json, pathlib, yaml
root = pathlib.Path("{project-root}")
record = json.loads((root / ".harness/installation.json").read_text())
print(record["platforms"])
for skill in sorted((root / ".agents/skills").glob("*/SKILL.md")):
    text = skill.read_text(encoding="utf-8")
    front = yaml.safe_load(text.split("---", 2)[1])
    assert front["name"] == skill.parent.name, skill
    assert front["description"], skill
print("ok")
PY
```

## Failure modes

| Symptom | Cause | Action |
|---|---|---|
| Root exists, catalog empty | Nested layout (`skills/<group>/<name>/SKILL.md`) | Flatten to `<name>/SKILL.md` |
| One skill missing | Invalid frontmatter, non-kebab-case name | Fix the frontmatter; DSH/Codex silently ignore it |
| Platform listed but root absent | Wrong `--platform` value | Re-run `install.py` or `package.py install` for that platform |
| Hooks expected but absent | DSH/OpenCode have no hook-file mechanism | Rules come from `AGENTS.md`; report `SKIPPED` |

## Output

Report the registered skill count per platform, the installation record, and any
capability reported as `SKIPPED`.
