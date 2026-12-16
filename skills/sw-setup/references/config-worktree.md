# ConfigureWorktree: 配置 Worktree 目录

## What Success Looks Like

The worktree directory exists, is gitignored, and `_context/config.yaml`
records the same `worktree_base` value.

## Deterministic layer

`package.py init --worktree-base <dir>` creates the directory and adds
`<dir>/` to `.gitignore`. Prefer it over hand-editing:

```bash
python package.py init --target {project-root} --worktree-base {worktree_base}
```

`init` writes the configured value, not a hard-coded `.worktree/`, and is
idempotent.

## Manual repair

Only when the project predates `init` or the setting changed by hand:

```bash
mkdir -p {worktree_base}
```

Add the path to `.gitignore` **without duplicating an existing entry**:

```bash
entry="{worktree_base}/"
grep -qxF "$entry" .gitignore 2>/dev/null || echo "$entry" >> .gitignore
```

`git check-ignore {worktree_base}` must succeed afterwards. Do not use
`git check-ignore` as the only check: it exits 1 for untracked-but-not-ignored
paths and 128 outside a repository.

## Update config

`_context/config.yaml` must agree with the directory:

```yaml
sw:
  worktree_base: "{worktree_base}"
```

If the config and the directory disagree, the config wins: re-run `init` or
rename the directory, then report the correction.

## Verify

| Check | Expected |
|---|---|
| Directory exists | true |
| `git check-ignore {worktree_base}` exit code | 0 |
| `_context/config.yaml` `sw.worktree_base` | equals `{worktree_base}` |
| Re-running `init` | creates nothing, appends nothing |
