---
name: sw-setup
description: "黑灯工厂安装、升级与工作区初始化 Agent。Use when installing, downloading, packaging, publishing, upgrading, or conversationally initializing Harness in a project or user directory. [trigger: 安装黑灯工厂, 配置hw, 初始化, 打包, 发布, 下载, 升级]"
metadata:
  version: "2.1.0"
  external_dependencies:
    - name: git
      version: ">=2.30"
      type: TOOL
      required: false
      purpose: remote Git package publishing and repository download
    - name: package.py
      version: "2.1.0"
      type: TOOL
      required: true
      purpose: verified package build, download, install, and workspace initialization
    - name: graph-wiki
      version: ">=0.3"
      type: TOOL
      required: false
      purpose: knowledge vault creation and semantic retrieval; installed by default during init
    - name: sw-knowledge-agent
      version: "*"
      type: SKILL
      required: false
      purpose: post-initialization service discovery and knowledge registration
---

# 黑灯工厂安装与初始化 (sw-setup)

## Overview

This Skill owns the Harness lifecycle before development starts: selecting a
package source, verifying and installing it, creating the shared workspace,
and handing control to `sw-controller`. It supports both a terminal command
and an Agent-led interview. The Agent interview is the user-facing entrypoint;
`package.py` is the deterministic execution layer.

**Contract version:** `2.1.0` (frontmatter metadata).

## Input Contract

The Agent must collect or resolve these values before writing files:

| Input | Required | Default / rule |
|---|---:|---|
| `target` | Yes | Project directory to initialize or install into. |
| `source` | No | Current Harness checkout, local package repository, archive URL, or remote Git package repository. |
| `scope` | No | `project`; `user` installs to the user directory when no explicit target is supplied. |
| `platforms` | No | `claude,codex,opencode,dsh`; the user may choose a subset. |
| `business_domain` | No | `general`; supported project variants are resolved by downstream skills. |
| `communication_language` | No | `Chinese`. |
| `user_name` | No | Empty string; never infer identity. |
| `worktree_base` | No | `{project-root}/.worktree`. |
| `enabled_reviewers` | No | `security,logic,performance`. |
| `merge_strategy` | No | `merge`. |
| `min_iteration_before_human` | No | `3`; written to `_context/config.yaml`. |
| `knowledge_base_auto_update` | No | `true`; written to `_context/config.yaml` only on first init. |
| `knowledge_base` | No | Enabled: `init` installs `graph-wiki-skills` when missing and creates `knowledge/base`. Only `--no-knowledge-base` disables it. |
| `knowledge_pack` | No | `software-knowledge`; passed to `graph-wiki setup --knowledge-pack`. |
| `adapters` | No | Default: skill adapters bound by `pipeline/bindings.yaml` plus bootstrap skills. Use `--all-skills` for every skill, `--minimal` for the four core skills, or `--adapters` for an explicit set. |
| `version` | No | Repository `latest`, or the explicit package version. |

Do not ask for values that can be safely defaulted. Do ask before a write if
the target, scope, package source, platform, or an existing configuration
would materially change the result.

## Agent Conversation Protocol

Start with a compact interview, then show a plan for confirmation:

1. Where should Harness be installed or initialized?
2. Is the source the current checkout, a local package repository, a remote
   Git repository, or a direct archive URL? Which version, if not `latest`?
3. Which agent platforms should be enabled: Claude Code, Codex, OpenCode,
   DeepSeek Harness (DSH), or all four?
4. What business domain, communication language, reviewer set, and worktree
   directory should the workspace use?
5. Are the proposed writes acceptable, including project config, hooks, the
   selected capability adapters, and the `knowledge/` skeleton?

After confirmation, run the CLI in non-interactive mode. Never ask the user to
manually copy skill directories as part of this flow. If `services/` is empty,
finish initialization but clearly report that the user must place one or more
independent Git source repositories under `services/{repository-name}/` before
development can start.

## Package Lifecycle

Use [references/package-lifecycle.md](references/package-lifecycle.md) for the
package manifest, repository index, command matrix, and failure handling.

The normal sequence is:

1. `build` creates a checksum-tracked `.tar.gz` package.
2. `publish` copies it to a local repository or commits and pushes it to a
   remote Git repository.
3. `download` resolves an explicit version or the repository's `latest` entry.
4. `install` verifies the archive, installs selected platforms, and records
   `.harness/installation.json`.
5. `init` creates the workspace skeleton and then installs the package.
6. Verify the target, report the package version, and route to
   `sw-controller`/`sw-knowledge-agent` for service discovery.

Examples:

```bash
python package.py build --version 2.0.0 --output dist
python package.py publish --package dist/harness-multiagents-2.0.0.tar.gz --repository /srv/harness-packages
python package.py download --source /srv/harness-packages --version 2.0.0 --output /tmp/downloads
python package.py install --source /srv/harness-packages --target /workspace/app --platform claude,codex
python package.py install --source . --target /workspace/app --platform dsh   # source checkout
python package.py install --source . --target /workspace/app --platform dsh \
  --adapters sw-tdd-agent,sw-reviewer-security                     # explicit adapters
python package.py init --target /workspace/app --platform all --business-domain general
```

Command flags (read from `package.py --help` at run time; do not assume):

| Command | Flags |
|---|---|
| `build` | `--source`, `--output`, `--version` |
| `publish` | `--package`, `--repository`, `--branch` |
| `download` | `--source`, `--output`, `--version` |
| `install` | `--source`, `--target`, `--scope project\|user`, `--platform`, `--version`, `--minimal`, `--all-skills`, `--adapters`, `--force`, `--dry-run`, `--break-system-packages` |
| `init` | `--target`, `--package`, `--version`, `--no-install`, `--platform`, `--minimal`, `--all-skills`, `--adapters`, `--business-domain`, `--language`, `--user-name`, `--worktree-base`, `--min-iteration-before-human`, `--enabled-reviewers`, `--merge-strategy`, `--break-system-packages` |

`--platform` accepts `claude,codex,opencode,dsh` or `all`. A remote repository
URL must be `git@…`, an `ssh://` URL, or end in `.git`; any other `https://`
value is treated as a local path.

Installation always runs the machine layer: the kernel wheels
`harness-document-contracts` and `harness-closed-loop`, the runtime wheel
`harness-closed-loop-runtime`, and their `PyYAML` runtime are pip-installed for
the interpreter that runs `python3` (hooks import `document_contracts`; kernel
commands use `python3 -m closed_loop`; scheduling and execution use
`python3 -m closed_loop_runtime`). Capability adapters
are installed separately: by default the skill adapters referenced by
`pipeline/bindings.yaml` plus bootstrap skills, or exactly the set selected by
`--all-skills`, `--minimal`, or `--adapters`. Agent templates and OpenCode skill
copies follow the same adapter selection. An externally managed Python (PEP 668)
fails with an explicit error unless `--break-system-packages` is passed or a
virtualenv interpreter is used.

Remote publishing requires Git credentials and explicit user authorization at
the time the `publish` command is run. A failed clone, push, checksum, or
manifest validation is a blocked setup—not permission to fall back to an
unverified archive.

## Workspace Setup Tasks

`init` creates these paths if absent and never overwrites existing config:

```text
{project-root}/
├── services/
├── knowledge/
│   ├── index.md
│   ├── README.md                  # authoring vs retrieval layer boundary
│   ├── requirements-tracker.yaml
│   ├── {patterns,decisions,lessons,contracts}/
│   ├── domains/
│   ├── services/
│   ├── requirements/
│   ├── reviews/
│   ├── base/                      # graph-wiki vault (created by init)
│   ├── value-assessment/
│   └── pipeline/{global-state.yaml,worktree-registry.yaml}
├── pipeline/                        # project control plane + DSH template specs
│   ├── policy.yaml
│   ├── capabilities.yaml
│   ├── bindings.yaml
│   ├── contracts/
│   ├── flows/
│   ├── examples/
│   └── README.md
├── _context/{config.yaml,config.user.yaml}
└── {worktree_base}/                 # default .worktree/, gitignored
```

`pipeline/` is installed once at the project root for every platform
combination. It is product code, not per-platform skill content; a reinstall
refreshes it and never touches the user's `knowledge/` entities. Reinstalling
also removes the framework-owned legacy files `pipeline/pipeline.py`,
`pipeline/adapters/export_dsh_templates.py`, and old
`pipeline/dsh-templates/sw-*.json`; old closure scripts are not installed.

`init` writes the deterministic skeleton itself — `services/`, the `knowledge/`
directories, `pipeline/global-state.yaml`,
`pipeline/worktree-registry.yaml`, `requirements-tracker.yaml`, both
`_context` files, `knowledge/index.md`, and the `{worktree_base}` directory
plus its `.gitignore` entry. Do not have the Agent hand-write those files, and
do not overwrite them on re-run.

## Control Plane

A normal project install also copies the `pipeline/` control plane into the
target project root. Verify it before starting development:

```bash
python3 -m closed_loop control --help
python3 -m closed_loop_runtime --help
python3 -m closed_loop_runtime dispatch --requirement REQ-... --json
```

The files under `pipeline/flows/` are **engine-neutral flow definitions**. The DSH adapter
(`pipeline/adapters/dsh.py`) compiles them into DSH templates; the generated YAML drafts
live under `pipeline/dsh-templates/`.
Creating the runnable `sw-design`/`sw-develop`/`sw-verify`/`sw-fix`/
`sw-release`/`sw-change` pipelines is a DSH host operation
(`sop_template preview` then `create`) and is intentionally separate from
package installation. `sw-setup` installs the specs and the CLI; it does not
write the DSH profile catalog.

`init` also builds the knowledge vault by default: it installs
`graph-wiki-skills` with pip when `graph-wiki` is not runnable, then runs
`graph-wiki setup --vault knowledge/base --project <root> --agent none
--knowledge-pack software-knowledge`. The vault is reused when it already
whose `.manifest.json` exists, so re-running `init` never rewrites it. A vault
directory without that manifest (an interrupted run) is repaired with
`graph-wiki setup --force`, reported as `action: repaired`; a non-empty
directory that is not a graph-wiki vault is left untouched and `init` fails. `graph-wiki` also writes
`.graph-wiki/config`, `.graph-wiki/WRITING.md`, and `.env` at the project root.
Pass `--no-knowledge-base` to skip all of this; without the vault,
`sw-grill-docs` and `sw-knowledge-agent` have no semantic retrieval source.

Per-requirement directories (`knowledge/requirements/{requirement-id}/`) are
created later by `sw-requirements-clarifier`.

The user must put source repositories under `services/` after initialization.
Project knowledge and workflow state stay under `knowledge/`; `_context/` is
reserved for configuration.

## Output Contract

Return a machine-readable summary and a short human report containing:

| Output | Required |
|---|---:|
| `status` | `READY`, `BLOCKED`, or `NEEDS_USER_INPUT`. |
| `package` / `version` | Resolved package identity and version when installation was requested. |
| `target` / `scope` / `platforms` | Exact installation destination and selected platforms. |
| `adapters` | Installed skill adapters, also stored in `.harness/installation.json`. |
| `created_paths` | New workspace paths; existing paths are not claimed as created. |
| `verification` | Manifest/checksum, installed entrypoints, config, and Git-ignore checks. |
| `next_action` | Put source repositories in `services/`, then invoke `sw-controller`. |
| `knowledge_base` | `{status, action: created\|reused\|repaired, vault: knowledge/base, knowledge_pack}` or `SKIPPED` when `--no-knowledge-base` was passed. `repaired` means an interrupted vault was completed with `graph-wiki setup --force`. |
| `dependency_status` | `USED`, `SKIPPED`, or `NOT_REQUESTED` for each external capability. |

## External Dependency Metadata

`package.py` is required and must be executed locally from the selected
package. It needs Python >= 3.10, `pip`, and network access when the machine
layer has to install `PyYAML`, and when `graph-wiki-skills` must be installed.
Git, `graph-wiki`, and `sw-knowledge-agent` are optional capabilities — except
that `graph-wiki` is used by default unless `--no-knowledge-base` is passed:

```text
USED — {dependency}; evidence: {command/result}
SKIPPED — {dependency}; reason: {unavailable or not requested}; impact: {limited capability}; fallback: {safe local behavior}
```

When Git is unavailable, local archive installation remains available but
remote Git publishing/download is `BLOCKED`. When `graph-wiki` cannot be
installed or `graph-wiki setup` fails, initialization is `BLOCKED` with the
installer's error; the only sanctioned fallback is an explicit
`--no-knowledge-base`, reported as `SKIPPED`. When `sw-knowledge-agent` is
unavailable, initialization still completes and service discovery is reported
as `SKIPPED`; do not invent a service registry.

## Acceptance Criteria

- Version and dependency metadata are present and match the executed package.
- The selected archive contains a valid manifest and every declared payload
  checksum verifies after extraction.
- Local publish updates `packages/index.json` and resolves `latest` correctly.
- Remote publish uses an explicit Git clone/commit/push sequence and reports
  failures without claiming success.
- Project and user/directory installation routes to the selected platform
  paths without silently changing unrelated files.
- Re-running `init` is idempotent and does not overwrite existing config.
- The Agent asks for the material choices, confirms the write plan, and
  produces the output contract above.
- A fresh project has `services/`, `knowledge/` (including a `knowledge/base`
  vault unless `--no-knowledge-base`), `_context/`, a gitignored worktree (the
  configured `worktree_base`, not a hard-coded `.worktree/`), and an explicit
  next action for adding source repositories.
- The graph-wiki capability is reported as `USED` with the resolved binary and
  vault path, or `SKIPPED` only when `--no-knowledge-base` was explicitly
  requested. A failed install or setup is `BLOCKED`, not a silent fallback.
- `sw-controller` is invoked only after setup verification passes.

## Verification

1. Run `python package.py --help` and the package lifecycle command relevant to
   the request.
2. Run `python -m pytest tests/test_package_manager.py -q` **from a source
   checkout only** — the built package does not ship `tests/`.
3. Verify the selected target paths and `.harness/installation.json`. The
   record's `version` comes from the package manifest, or from
   `package.py`'s `DEFAULT_VERSION` when installing from the current checkout.
   The manifest schema version (`1.0.0`) is not the package version. Re-running
   an identical install leaves the record byte-identical: `installed_at` changes
   only when package, version, scope, or the platform set changes.
4. Verify the selected platform root exists and matches the platform:
   `.claude/skills/` (Claude Code), `.agents/skills/` (Codex),
   `.agents/skills/` (DSH shares this root with Codex), or `skills/` +
   `.opencode/` (OpenCode). DSH and OpenCode installs do not include hooks;
   Codex and DSH installs do not include `agents/*.md`.
5. Verify the vault: `knowledge/base/.manifest.json` and
   `knowledge/base/_meta/context/wiki-context.json` exist, and
   `graph-wiki --version` resolves. Re-running `init` must report
   `knowledge_base.action: reused` and change nothing.
6. Verify `services/` contains the user-provided source repository before
   beginning a development workflow.
