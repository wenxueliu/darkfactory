# InitializeMemory: 初始化共享内存

## What Success Looks Like

The workspace skeleton exists with valid initial state files, and the Agent can
report exactly which paths were created versus already present.

## Deterministic layer

`package.py init` owns the skeleton. Do not hand-create these paths, and do not
rewrite files that already exist:

```bash
python package.py init --target {project-root} --platform claude,codex,opencode,dsh \
  --business-domain general --language Chinese
```

It creates:

```text
{project-root}/
├── services/
├── knowledge/
│   ├── index.md
│   ├── requirements-tracker.yaml
│   ├── patterns/ decisions/ lessons/ contracts/
│   ├── domains/ services/ requirements/ value-assessment/ reviews/
│   └── sw-controller/{global-state.yaml,worktree-registry.yaml}
├── _context/{config.yaml,config.user.yaml}
├── {worktree_base}/            # default .worktree/
├── .gitignore                  # gains "{worktree_base}/"
├── .graph-wiki/{config,WRITING.md}   # graph-wiki project config
└── .env                        # OBSIDIAN_VAULT_PATH
```

plus the `knowledge/base/` vault, built by `graph-wiki setup --agent none`
(graph-wiki is pip-installed when missing).

The Agent's job is to verify the result, report `created_paths` from the CLI
JSON output, and fill in the business context — not to reproduce this tree by
hand.

## Deferred paths

These are created later by the owning skill; `init` must not create them:

| Path | Owner |
|---|---|
| `knowledge/requirements/{requirement-id}/` | `sw-requirements-clarifier` |
| `knowledge/test-cases/` + `index.yaml` | `closed_loop trace index` (`sw-traceability`) |
| `knowledge/issues/` + `index.yaml` | `closed_loop issue index` (`sw-issue-manager`) |
| `knowledge/tasks.yaml` | `sw-task-decomposer` |
| `knowledge/designs/`, `knowledge/plans/` | design and planning skills |

The vault is created by `init` unless `--no-knowledge-base` is passed. If the
graph-wiki install or setup fails, initialization is `BLOCKED`; do not silently
continue with an empty `knowledge/base`, and do not create a second knowledge
tree.

## Templates

`references/*-template.yaml` are **valid YAML** starting points. They are for
the skills that own the file later (`sw-task-decomposer`, `sw-controller`,
`sw-worktree-controller`), and for repair when an existing state file is
corrupt. Do not overwrite an existing state file with a template.

| File | Owner |
|---|---|
| `knowledge/requirements-tracker.yaml` | `sw-controller` / `sw-traceability` |
| `knowledge/tasks.yaml` | `sw-task-decomposer` |
| `knowledge/pipeline/global-state.yaml` | `sw-controller` |
| `knowledge/pipeline/worktree-registry.yaml` | `sw-worktree-controller` |

## Verify

1. `python -c "import yaml,sys; [yaml.safe_load(open(p)) for p in sys.argv[1:]]" knowledge/requirements-tracker.yaml knowledge/pipeline/global-state.yaml knowledge/pipeline/worktree-registry.yaml` succeeds.
2. `.gitignore` contains the configured `{worktree_base}/`.
3. Re-running `init` returns `created: []`, reports
   `knowledge_base.action: reused`, and rewrites nothing — including
   `.harness/installation.json`, whose `installed_at` only changes when the
   package, version, scope, or platform set changes.

## Post-initialization source repository requirement

The setup skill does not clone or infer business source code. After
initialization, the user must place every repository to be modified under
`services/{repository-name}/`. One repository is valid and follows the same
discovery and gate flow as multiple repositories.

An empty `services/` is **not** a setup failure: initialization reports
`READY` with a blocked handoff, and `sw-controller` must not start a development
workflow until at least one repository exists.

## Output

Report created structure, deferred paths, and any capability that reported
`SKIPPED`.
