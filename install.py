#!/usr/bin/env python3
"""Harness Multiagents — One-Click Install Script.

Copies Agent skill files from the multiagents source tree to Claude Code, Codex,
DeepSeek Harness, or any combination.

Installation targets:
  --claude           .claude/skills/  .claude/agents/   (project)
                     ~/.claude/skills/  ~/.claude/agents/   (user)
  --codex            .agents/skills/  (project)  or  ~/.agents/skills/  (user)
  --dsh              .agents/skills/  (project)  or  ~/.agents/skills/  (user)

DeepSeek Harness discovers skills from `.agents/skills`, the same project and
user roots Codex uses. There is no separate DSH root: `--dsh` writes the shared
root but skips Codex hook configuration and Claude-style `agents/*.md`
templates, so a DSH-only project stays free of `.codex/` files.
"""

import argparse
import base64
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

# ---- constants ----------------------------------------------------------

SCRIPT_DIR = Path(__file__).resolve().parent
SOURCE_SKILLS = SCRIPT_DIR / "skills"
SOURCE_AGENTS = SCRIPT_DIR / "agents"
SOURCE_HOOKS = SCRIPT_DIR / "hooks"
SOURCE_PIPELINE = SCRIPT_DIR / "pipeline"
SOURCE_DOCUMENT_CONTRACTS = SCRIPT_DIR / "document_contracts"
DOCUMENT_CONTRACTS_DIST = "harness_document_contracts"
DOCUMENT_CONTRACTS_NAME = "harness-document-contracts"
DOCUMENT_CONTRACTS_VERSION = "1.0.0"
SOURCE_CLOSED_LOOP = SCRIPT_DIR / "closed_loop"
SOURCE_CLOSED_LOOP_RUNTIME = SCRIPT_DIR / "closed_loop_runtime"
SOURCE_PIPELINE_BINDINGS = SOURCE_PIPELINE / "bindings.yaml"
CLOSED_LOOP_DIST = "harness_closed_loop"
CLOSED_LOOP_NAME = "harness-closed-loop"
CLOSED_LOOP_VERSION = "0.1.0"
CLOSED_LOOP_RUNTIME_DIST = "harness_closed_loop_runtime"
CLOSED_LOOP_RUNTIME_NAME = "harness-closed-loop-runtime"
CLOSED_LOOP_RUNTIME_VERSION = "0.1.0"
DOCUMENT_CONTRACTS_RUNTIME_MODULES = {"yaml": "PyYAML>=6.0"}

MINIMAL_SKILLS = {
    "sw-controller",
    "sw-tdd-agent",
    "sw-reviewer-logic",
    "sw-worktree-controller",
}

# Skills that are not capability adapters but are required to bootstrap and
# maintain a Harness workspace. Everything else is installed only when a
# capability binding selects it, or when the operator asks explicitly.
BOOTSTRAP_SKILLS = {
    "sw-setup",
    "sw-knowledge-agent",
    "using-harness",
}

# Paths from the pre-P5 layout. They live under framework-owned pipeline/ so a
# reinstall may remove them; root-level user files are never deleted.
LEGACY_PIPELINE_PATHS = (
    "pipeline.py",
    "adapters/export_dsh_templates.py",
)

PLATFORM_CLAUDE = "claude"
PLATFORM_CODEX = "codex"
PLATFORM_DSH = "dsh"

COPY_INDENT = "  "

# ---- platform target definitions ----------------------------------------
# Each platform has its own sub-path under a user/home or project root.

PLATFORM_CONFIG = {
    PLATFORM_CLAUDE: {
        "label": "Claude Code",
        "project_skills": ".claude/skills",
        "user_skills": Path.home() / ".claude" / "skills",
        "project_agents": ".claude/agents",
        "user_agents": Path.home() / ".claude" / "agents",
        "invoke_hint": "/sw-controller",
    },
    PLATFORM_CODEX: {
        "label": "Codex",
        "project_skills": ".agents/skills",
        "user_skills": Path.home() / ".agents" / "skills",
        "project_agents": ".agents/skills",
        "user_agents": Path.home() / ".agents" / "skills",
        "invoke_hint": "sw-controller (after restart)",
    },
    PLATFORM_DSH: {
        "label": "DeepSeek Harness",
        # DSH reads the Codex skill roots; there is no DSH-specific directory.
        "project_skills": ".agents/skills",
        "user_skills": Path.home() / ".agents" / "skills",
        # DSH subagents are agent presets, not Markdown agent files.
        "project_agents": "",
        "user_agents": "",
        "invoke_hint": "skill sw-controller",
    },
}


# ---- helpers ------------------------------------------------------------

def error(msg: str) -> None:
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(1)


def warn(msg: str) -> None:
    print(f"WARN: {msg}", file=sys.stderr)


def info(msg: str) -> None:
    print(f"{COPY_INDENT}{msg}")


def success(msg: str) -> None:
    print(f"SUCCESS: {msg}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="install.py",
        description="One-click Harness multi-agent skill installer",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "EXAMPLES:\n"
            "  python install.py                                    # current dir, Claude\n"
            "  python install.py --codex                            # current dir, Codex\n"
            "  python install.py --dsh                              # current dir, DeepSeek Harness\n"
            "  python install.py --claude --codex --dsh             # current dir, all three\n"
            "  python install.py --target /path/to/project          # specific project\n"
            "  python install.py --user                             # user-wide, Claude\n"
            "  python install.py --user --claude --codex --minimal  # user-wide, both\n"
            "  python install.py --target /tmp/test --dry-run       # preview\n"
            "\n"
            "MINIMAL SKILLS (4):\n"
            "  sw-controller          Top-level orchestrator\n"
            "  sw-tdd-agent           TDD execution: RED -> GREEN -> REFACTOR\n"
            "  sw-reviewer-logic      Logic review: correctness + edge cases\n"
            "  sw-worktree-controller Single-task coordinator\n"
            "\n"
            "DEFAULT: adapters referenced by pipeline/bindings.yaml + bootstrap skills\n"
            "FULL --all-skills: every skill directory under skills/ (excluding reports/)\n"
            "\n"
            "Agent templates (agents/*.md) are installed for Claude Code only; DSH uses\n"
            "skills directly and has no Markdown agent-file convention."
        ),
    )
    parser.add_argument(
        "--user",
        action="store_true",
        help="Install globally to user home (default: install to current directory)",
    )
    parser.add_argument(
        "--target",
        type=str,
        default="",
        metavar="PATH",
        help="Install into specific project directory (default: current dir)",
    )
    parser.add_argument(
        "--claude",
        action="store_true",
        dest="claude",
        help="Install for Claude Code (default)",
    )
    parser.add_argument(
        "--codex",
        action="store_true",
        dest="codex",
        help="Install for Codex",
    )
    parser.add_argument(
        "--dsh",
        action="store_true",
        dest="dsh",
        help="Install for DeepSeek Harness (shared .agents/skills root; no hooks or agent templates)",
    )
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument(
        "--minimal",
        action="store_true",
        help="Install only 4 essential skills",
    )
    selection.add_argument(
        "--all-skills",
        action="store_true",
        dest="all_skills",
        help="Install every skill directory under skills/",
    )
    selection.add_argument(
        "--adapters",
        action="append",
        metavar="NAME[,NAME]",
        help=(
            "Install only these skill adapters (repeatable, comma-separated). "
            "The default is the skill adapters referenced by pipeline/bindings.yaml "
            "plus bootstrap skills"
        ),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview what would happen; no changes",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Skip confirmation prompt",
    )
    parser.add_argument(
        "--break-system-packages",
        action="store_true",
        help="Allow pip to install the machine layer into an externally managed Python (PEP 668)",
    )
    return parser


# ---- argument parsing ---------------------------------------------------

def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.user and args.target:
        error("--user and --target are mutually exclusive.")

    if args.target:
        target = Path(args.target).resolve()
        if not target.exists():
            error(f"--target path '{args.target}' does not exist.")
        if not target.is_dir():
            error(f"--target '{args.target}' is not a directory.")
        args.target = target

    if not SOURCE_SKILLS.is_dir():
        error(f"Source skills/ not found at {SOURCE_SKILLS}")

    # Default: install to current directory when neither --user nor --target given
    if not args.user and not args.target:
        args.target = Path.cwd()

    # Default: --claude only when no platform is specified
    if not args.claude and not args.codex and not getattr(args, "dsh", False):
        args.claude = True

    return args


# ---- skill discovery ----------------------------------------------------

def _parse_binding_skill_adapters(text: str) -> set[str]:
    """Extract skill adapter names from pipeline/bindings.yaml.

    PyYAML is installed as part of the machine layer, but selection must also
    work before the machine layer is present (and in dry-run mode). The small
    fallback parser handles the simple ``bindings:`` list shape used by the
    control plane.
    """
    try:
        import yaml
    except ImportError:
        yaml = None
    if yaml is not None:
        try:
            data = yaml.safe_load(text)
        except Exception:
            data = None
        if isinstance(data, dict) and isinstance(data.get("bindings"), list):
            skills: set[str] = set()
            for record in data["bindings"]:
                if not isinstance(record, dict):
                    continue
                adapter = record.get("adapter") or {}
                if not isinstance(adapter, dict):
                    continue
                if adapter.get("type") == "skill" and isinstance(adapter.get("name"), str):
                    skills.add(adapter["name"].strip())
            return {name for name in skills if name}

    skills = set()
    current: dict[str, str] = {}

    def flush() -> None:
        if current.get("type") == "skill" and current.get("name"):
            skills.add(current["name"])

    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("- "):
            flush()
            current = {}
            line = line[2:].strip()
        match = re.match(r"^(type|name):\s*['\"]?([A-Za-z0-9_.-]+)['\"]?$", line)
        if match:
            current[match.group(1)] = match.group(2)
    flush()
    return skills


def _required_skill_adapters() -> set[str]:
    if not SOURCE_PIPELINE_BINDINGS.is_file():
        return set()
    return _parse_binding_skill_adapters(
        SOURCE_PIPELINE_BINDINGS.read_text(encoding="utf-8")
    )


def _requested_adapters(args: argparse.Namespace) -> list[str] | None:
    raw = getattr(args, "adapters", None)
    if not raw:
        return None
    values = raw if isinstance(raw, list) else [raw]
    names: list[str] = []
    for group in values:
        for item in str(group).split(","):
            name = item.strip()
            if name and name not in names:
                names.append(name)
    return names or None


def _agent_skill_name(agent_file: Path) -> str | None:
    """Map an agents/*.md template back to the skill it belongs to."""
    stem = agent_file.stem
    if (SOURCE_SKILLS / stem).is_dir():
        return stem
    if stem.endswith("-agent") and (SOURCE_SKILLS / stem[:-len("-agent")]).is_dir():
        return stem[:-len("-agent")]
    return None


def _agent_files(skill_list: list[str] | None = None) -> list[Path]:
    files = sorted(SOURCE_AGENTS.glob("*.md")) if SOURCE_AGENTS.is_dir() else []
    if skill_list is None:
        return files
    selected = set(skill_list)
    return [
        path for path in files
        if _agent_skill_name(path) in selected
    ]


def get_skill_list(args: argparse.Namespace) -> list[str]:
    """Return the skill adapters selected for this installation."""
    all_skills = sorted(
        d.name
        for d in SOURCE_SKILLS.iterdir()
        if d.is_dir() and d.name != "reports"
    )
    requested = _requested_adapters(args)
    if requested:
        missing = sorted(set(requested) - set(all_skills))
        if missing:
            error("unknown skill adapter(s): " + ", ".join(missing))
        return sorted(requested)
    if getattr(args, "all_skills", False):
        return all_skills
    if args.minimal:
        return sorted(s for s in all_skills if s in MINIMAL_SKILLS)

    required = _required_skill_adapters()
    if not required:
        warn(
            "pipeline/bindings.yaml has no skill adapters; "
            "install all skills by default"
        )
        return all_skills
    missing = sorted(required - set(all_skills))
    if missing:
        error(
            "required capability adapters are missing from skills/: "
            + ", ".join(missing)
        )
    selected = set(required)
    selected.update(s for s in BOOTSTRAP_SKILLS if s in all_skills)
    return sorted(selected)


# ---- platform resolution ------------------------------------------------

def get_platform_roots(args: argparse.Namespace) -> dict[str, Path]:
    """Return {platform: root_dir} dict for selected platforms."""
    roots: dict[str, Path] = {}

    active_platforms = []
    if args.claude:
        active_platforms.append(PLATFORM_CLAUDE)
    if args.codex:
        active_platforms.append(PLATFORM_CODEX)
    if getattr(args, "dsh", False):
        active_platforms.append(PLATFORM_DSH)

    for plat in active_platforms:
        cfg = PLATFORM_CONFIG[plat]
        if args.user:
            root = cfg["user_skills"]
        else:
            assert args.target is not None
            root = args.target / cfg["project_skills"]
        # DSH and Codex share the .agents/skills root. Keep the first selection
        # so a combined install writes each skill copy once.
        if any(existing.resolve() == root.resolve() for existing in roots.values()):
            continue
        roots[plat] = root

    return roots



# ---- pipeline control plane ---------------------------------------------

def install_pipeline(args: argparse.Namespace, dry_run: bool) -> None:
    """Copy the project-scoped control plane (pipeline/) into the target.

    The pipeline is project state-adjacent product code, not a per-platform
    skill: it is installed once at the project root, independent of whether
    Claude/Codex/DSH was selected. User-scope installs skip it because its
    paths and policy are resolved from the project root.
    """
    if getattr(args, "user", False):
        warn("pipeline/ is project-scoped; skipped for --user install")
        return
    target = getattr(args, "target", None)
    if target is None:
        warn("pipeline/ install skipped: no project target")
        return
    if not SOURCE_PIPELINE.is_dir():
        warn(f"pipeline/ not found at {SOURCE_PIPELINE}; skipping control plane.")
        return
    destination = Path(target) / "pipeline"
    if dry_run:
        info(f"[pipeline] {SOURCE_PIPELINE} -> {destination}/")
        return
    shutil.copytree(
        SOURCE_PIPELINE,
        destination,
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache"),
    )
    for relative in LEGACY_PIPELINE_PATHS:
        legacy = destination / relative
        if legacy.is_file():
            legacy.unlink()
    for legacy_json in (destination / "dsh-templates").glob("sw-*.json"):
        legacy_json.unlink()
    success(f"[pipeline] Installed control plane to {destination}")


# ---- confirmation -------------------------------------------------------

def confirm_or_exit(
    args: argparse.Namespace,
    skill_list: list[str],
    platform_roots: dict[str, Path],
) -> None:
    skill_count = len(skill_list)
    if args.force or args.dry_run:
        return

    agent_count = len(_agent_files(skill_list))

    print()
    for plat, root in platform_roots.items():
        cfg = PLATFORM_CONFIG[plat]
        label = cfg["label"]
        print(f"  [{label}] {skill_count} skills -> {root}/")
        if agent_count and plat == PLATFORM_CLAUDE:
            if args.user:
                agents_root = cfg["user_agents"]
            else:
                assert args.target is not None
                agents_root = args.target / cfg["project_agents"]
            print(f"  [{label}] {agent_count} agents  -> {agents_root}/")
    print()

    confirm = input("  Proceed? [y/N] ").strip().lower()
    if confirm not in ("y", "yes"):
        print("  Cancelled.")
        sys.exit(0)


# ---- install skills -----------------------------------------------------

def install_skills(
    args: argparse.Namespace,
    skill_list: list[str],
    platform_roots: dict[str, Path],
    dry_run: bool,
) -> None:
    for plat, dest_root in platform_roots.items():
        label = PLATFORM_CONFIG[plat]["label"]

        if not dry_run:
            dest_root.mkdir(parents=True, exist_ok=True)
        else:
            print(f"[DRY-RUN] mkdir -p \"{dest_root}\"")
            continue

        count = 0
        for skill_name in skill_list:
            src = SOURCE_SKILLS / skill_name
            dst = dest_root / skill_name

            info(f"[{label}] {skill_name} ...")
            if dst.exists():
                shutil.rmtree(dst)
            shutil.copytree(src, dst, symlinks=False)
            count += 1

        success(f"[{label}] Installed {count} skill(s) to {dest_root}")

    if dry_run:
        for plat, dest_root in platform_roots.items():
            label = PLATFORM_CONFIG[plat]["label"]
            for skill_name in skill_list:
                info(f"[{label}] {skill_name} -> {dest_root / skill_name}/")


# ---- install agent templates ---------------------------------------------

def install_agent_templates(
    args: argparse.Namespace,
    platform_roots: dict[str, Path],
    dry_run: bool,
    skill_list: list[str] | None = None,
) -> None:
    """Copy agents/*.md standalone templates per platform."""
    if not SOURCE_AGENTS.is_dir():
        warn(f"agents/ not found at {SOURCE_AGENTS}; skipping agent templates.")
        return

    agent_files = _agent_files(skill_list)
    if not agent_files:
        return
    for plat, _skills_root in platform_roots.items():
        cfg = PLATFORM_CONFIG[plat]
        # Agent templates are a Claude Code convention. Codex has no agent-file
        # directory, and DSH subagents are prompt/preset composed.
        if plat != PLATFORM_CLAUDE or not cfg.get("project_agents"):
            continue
        label = cfg["label"]
        if args.user:
            dest_root = cfg["user_agents"]
        else:
            assert args.target is not None
            dest_root = args.target / cfg["project_agents"]

        if dry_run:
            for agent_file in agent_files:
                info(f"[{label}] {agent_file.name} -> {dest_root}/")
            continue

        dest_root.mkdir(parents=True, exist_ok=True)

        count = 0
        for agent_file in agent_files:
            info(f"[{label}] {agent_file.name} ...")
            shutil.copy2(agent_file, dest_root)
            count += 1

        success(f"[{label}] Installed {count} agent template(s) to {dest_root}")


# ---- hook settings template ---------------------------------------------

HOOK_SETTINGS_TEMPLATE: dict = {
    "hooks": {
        "SessionStart": [
            {
                "matcher": "startup|clear|compact",
                "hooks": [
                    {
                        "type": "command",
                        "command": "python3 \"${workspaceFolder}/hooks/session-start.py\"",
                        "additionalContextLimit": 5000,
                    }
                ],
            }
        ],
        "PostToolUse": [
            {
                "matcher": "Bash|Write|Edit|Read|Grep|Glob|Agent|TodoWrite|Skill|apply_patch|exec_command|view_image|web_search",
                "hooks": [
                    {
                        "type": "command",
                        "command": "python3 \"${workspaceFolder}/hooks/works-boundary.py\"",
                        "timeout": 5,
                        "additionalContextLimit": 2000,
                    }
                ],
                "description": "Re-check Works state after every tool boundary",
            },
            {
                "matcher": "Bash|Write|Edit|Read|Grep|Glob|Agent|TodoWrite|Skill",
                "hooks": [
                    {
                        "type": "command",
                        "command": "python3 \"${workspaceFolder}/hooks/delegation-reminder.py\"",
                        "timeout": 5,
                    }
                ],
                "description": "Remind orchestrator agents to delegate work to specialized subagents",
            },
            {
                "matcher": "Read|Write|Edit",
                "hooks": [
                    {
                        "type": "command",
                        "command": "python3 \"${workspaceFolder}/hooks/rules-injector.py\"",
                        "timeout": 10,
                        "additionalContextLimit": 5000,
                    }
                ],
                "description": "Inject nearby project rules (AGENTS.md/CLAUDE.md) into tool output",
            },
            {
                "matcher": "Read",
                "hooks": [
                    {
                        "type": "command",
                        "command": "python3 \"${workspaceFolder}/hooks/write-safety-guard-read.py\"",
                        "timeout": 3,
                    }
                ],
                "description": "Track file reads for write-safety-guard",
            },
        ],
        "PreToolUse": [
            {
                "matcher": "Bash|Write|Edit|Read|Grep|Glob|Agent|TodoWrite|Skill|apply_patch|exec_command|view_image|web_search",
                "hooks": [
                    {
                        "type": "command",
                        "command": "python3 \"${workspaceFolder}/hooks/works-next-guard.py\"",
                        "timeout": 5,
                    }
                ],
                "description": "Block tools until pending Works feedback is processed",
            },
            {
                "matcher": "Write|Edit|apply_patch",
                "hooks": [
                    {
                        "type": "command",
                        "command": "python3 \"${workspaceFolder}/hooks/write-safety-guard.py\"",
                        "timeout": 5,
                    }
                ],
                "description": "Block writes to existing files that haven't been read this session",
            },
            {
                "matcher": "Agent|Write|Edit|apply_patch",
                "hooks": [
                    {
                        "type": "command",
                        "command": "python3 \"${workspaceFolder}/hooks/ideation-gate.py\"",
                        "timeout": 5,
                    }
                ],
                "description": "Block delegation to implementation agents before ideation phase is complete",
            },
        ],
        "PreCompact": [
            {
                "matcher": "",
                "hooks": [
                    {
                        "type": "command",
                        "command": "python3 \"${workspaceFolder}/hooks/hook-cleanup.py\"",
                        "timeout": 3,
                    }
                ],
                "description": "Clear per-session hook state before context compaction",
            },
        ],
        "UserPromptSubmit": [
            {
                "matcher": "",
                "hooks": [
                    {
                        "type": "command",
                        "command": "python3 \"${workspaceFolder}/hooks/works-feedback-ingest.py\"",
                        "timeout": 5,
                        "additionalContextLimit": 2000,
                    }
                ],
                "description": "Persist user messages into the active Works inbox",
            },
            {
                "matcher": "",
                "hooks": [
                    {
                        "type": "command",
                        "command": "python3 \"${workspaceFolder}/hooks/user-prompt-clarifier.py\"",
                        "timeout": 3,
                        "additionalContextLimit": 3000,
                    }
                ],
                "description": "Nudge implementation requests toward requirements clarification",
            },
        ],
    }
}


def deep_merge(base: dict, override: dict) -> dict:
    """Recursively merge override into base. override values take precedence."""
    result = base.copy()
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = value
    return result


# ---- install hooks ------------------------------------------------------

def install_hooks(
    args: argparse.Namespace,
    platform_roots: dict[str, Path],
    dry_run: bool,
) -> None:
    """Install lifecycle hooks for each selected platform."""
    if not SOURCE_HOOKS.is_dir():
        warn("hooks/ not found; skipping hook installation.")
        return

    if args.claude:
        install_claude_hooks(args, dry_run)
    if args.codex:
        install_codex_hooks(args, dry_run)
    if getattr(args, "dsh", False):
        info(
            "[DeepSeek Harness] hooks are Claude Code/Codex configuration; "
            "DSH has no equivalent hook file. Behavioral rules are delivered "
            "through AGENTS.md instead."
        )


def copy_hook_scripts(dest_hooks: Path) -> int:
    """Copy Python hook entry points without tests or runtime state."""
    dest_hooks.mkdir(parents=True, exist_ok=True)
    for legacy_name in (
        "session-start", "hook-cleanup", "delegation-reminder", "rules-injector",
        "write-safety-guard", "write-safety-guard-read", "run-hook.cmd",
    ):
        legacy = dest_hooks / legacy_name
        if legacy.is_file():
            legacy.unlink()
    count = 0
    for source in sorted(SOURCE_HOOKS.glob("*.py")):
        shutil.copy2(source, dest_hooks / source.name)
        count += 1
    return count


class InstallError(RuntimeError):
    """Raised when the machine-layer package cannot be installed."""


def _wheel_record_hash(data: bytes) -> str:
    digest = hashlib.sha256(data).digest()
    encoded = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return f"sha256={encoded}"


def _build_pure_python_wheel(
    output_dir: Path,
    source_root: Path,
    package_name: str,
    distribution: str,
    name: str,
    version: str,
    summary: str,
) -> Path:
    """Build a pure-Python wheel without setuptools for offline installation."""
    package_dir = source_root / package_name
    if not package_dir.is_dir():
        raise InstallError(f"{package_name}/ not found under {source_root}")

    output_dir.mkdir(parents=True, exist_ok=True)
    wheel_name = f"{distribution}-{version}-py3-none-any.whl"
    wheel_path = output_dir / wheel_name
    dist_info = f"{distribution}-{version}.dist-info"

    entries: list[tuple[str, bytes]] = []
    for path in sorted(package_dir.rglob("*")):
        if path.is_dir() or path.suffix in {".pyc", ".pyo"}:
            continue
        if "__pycache__" in path.parts:
            continue
        relative = path.relative_to(source_root).as_posix()
        entries.append((relative, path.read_bytes()))

    metadata = (
        "Metadata-Version: 2.1\n"
        f"Name: {name}\n"
        f"Version: {version}\n"
        f"Summary: {summary}\n"
        "Requires-Python: >=3.10\n"
        "Requires-Dist: PyYAML>=6.0\n"
    )
    wheel_metadata = (
        "Wheel-Version: 1.0\n"
        "Generator: harness-installer\n"
        "Root-Is-Purelib: true\n"
        "Tag: py3-none-any\n"
    )
    entries.append((f"{dist_info}/METADATA", metadata.encode("utf-8")))
    entries.append((f"{dist_info}/WHEEL", wheel_metadata.encode("utf-8")))

    record_lines = [
        f"{name},{_wheel_record_hash(data)},{len(data)}" for name, data in entries
    ]
    record_lines.append(f"{dist_info}/RECORD,,")
    entries.append(
        (f"{dist_info}/RECORD", ("\n".join(record_lines) + "\n").encode("utf-8"))
    )

    with zipfile.ZipFile(wheel_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries:
            archive.writestr(name, data)
    return wheel_path


def build_document_contracts_wheel(
    output_dir: Path, source_root: Path = SCRIPT_DIR
) -> Path:
    """Build a pure-Python wheel for ``document_contracts`` without setuptools."""
    return _build_pure_python_wheel(
        output_dir,
        source_root,
        "document_contracts",
        DOCUMENT_CONTRACTS_DIST,
        DOCUMENT_CONTRACTS_NAME,
        DOCUMENT_CONTRACTS_VERSION,
        "Machine-layer document contract resolver and validator for Harness",
    )


def build_closed_loop_wheel(
    output_dir: Path, source_root: Path = SCRIPT_DIR
) -> Path:
    """Build the pure-Python kernel wheel for the closed-loop framework."""
    return _build_pure_python_wheel(
        output_dir,
        source_root,
        "closed_loop",
        CLOSED_LOOP_DIST,
        CLOSED_LOOP_NAME,
        CLOSED_LOOP_VERSION,
        "Skill-independent closed-loop kernel for Harness",
    )


def build_closed_loop_runtime_wheel(
    output_dir: Path, source_root: Path = SCRIPT_DIR
) -> Path:
    """Build the pure-Python runtime wheel for scheduling and engines."""
    return _build_pure_python_wheel(
        output_dir,
        source_root,
        "closed_loop_runtime",
        CLOSED_LOOP_RUNTIME_DIST,
        CLOSED_LOOP_RUNTIME_NAME,
        CLOSED_LOOP_RUNTIME_VERSION,
        "Runtime scheduler, service locks, and engine adapters for Harness",
    )


def _module_available(python_executable: str, module: str) -> bool:
    result = subprocess.run(
        [python_executable, "-c", f"import {module}"],
        capture_output=True,
        text=True,
    )
    return result.returncode == 0


def _pip_install(
    python_executable: str,
    packages: list[str],
    *,
    break_system_packages: bool,
    user: bool,
    extra_args: tuple[str, ...] = (),
) -> subprocess.CompletedProcess:
    command = [
        python_executable,
        "-m",
        "pip",
        "install",
        "--quiet",
        "--no-input",
        "--disable-pip-version-check",
    ]
    if user and python_executable == sys.executable and sys.prefix == sys.base_prefix:
        command.append("--user")
    if break_system_packages:
        command.append("--break-system-packages")
    command.extend(extra_args)
    command.extend(packages)
    return subprocess.run(command, capture_output=True, text=True)


def _pip_failure_hint(result: subprocess.CompletedProcess) -> str:
    stderr = (result.stderr or "").strip()
    if "externally-managed-environment" in stderr:
        return (
            "This interpreter is externally managed (PEP 668). Create a virtualenv "
            "and install from it, or re-run with --break-system-packages."
        )
    if "No module named pip" in stderr:
        return "pip is not available for this interpreter; install pip or use a virtualenv."
    return stderr.splitlines()[-1] if stderr else "pip returned a non-zero exit code."


def install_machine_layer(
    python_executable: str = sys.executable,
    *,
    source_root: Path = SCRIPT_DIR,
    break_system_packages: bool = False,
    user: bool = False,
    dry_run: bool = False,
) -> dict[str, str]:
    """Install the machine-layer packages into the Python environment."""
    if dry_run:
        info(
            f"[machine layer] pip install {DOCUMENT_CONTRACTS_NAME} "
            f"{CLOSED_LOOP_NAME} {CLOSED_LOOP_RUNTIME_NAME} -> {python_executable}"
        )
        return {"status": "DRY_RUN", "python": python_executable}

    for module, requirement in DOCUMENT_CONTRACTS_RUNTIME_MODULES.items():
        if _module_available(python_executable, module):
            continue
        info(f"[machine layer] installing runtime dependency {requirement}")
        result = _pip_install(
            python_executable,
            [requirement],
            break_system_packages=break_system_packages,
            user=user,
            extra_args=("--no-input",),
        )
        if result.returncode != 0:
            raise InstallError(
                f"Cannot install {requirement} for {python_executable}: "
                f"{_pip_failure_hint(result)}"
            )

    with tempfile.TemporaryDirectory(prefix="harness-contracts-wheel-") as temporary:
        wheels = [
            build_document_contracts_wheel(Path(temporary), source_root),
            build_closed_loop_wheel(Path(temporary), source_root),
            build_closed_loop_runtime_wheel(Path(temporary), source_root),
        ]
        result = _pip_install(
            python_executable,
            [str(wheel) for wheel in wheels],
            break_system_packages=break_system_packages,
            user=user,
            extra_args=("--no-index", "--no-deps", "--force-reinstall"),
        )
    if result.returncode != 0:
        raise InstallError(
            f"Cannot install machine-layer packages: {_pip_failure_hint(result)}"
        )

    for module, distribution in (
        ("document_contracts", DOCUMENT_CONTRACTS_NAME),
        ("closed_loop", CLOSED_LOOP_NAME),
        ("closed_loop_runtime", CLOSED_LOOP_RUNTIME_NAME),
    ):
        if not _module_available(python_executable, module):
            raise InstallError(
                f"{distribution} was installed but is not importable by "
                f"{python_executable}. Hooks run with `python3`; install with the "
                "same interpreter that `python3` resolves to."
            )

    info(
        f"[machine layer] {DOCUMENT_CONTRACTS_NAME}, {CLOSED_LOOP_NAME}, and "
        f"{CLOSED_LOOP_RUNTIME_NAME} installed into {python_executable}"
    )
    return {
        "status": "READY",
        "python": python_executable,
        "version": DOCUMENT_CONTRACTS_VERSION,
        "closed_loop_version": CLOSED_LOOP_VERSION,
        "closed_loop_runtime_version": CLOSED_LOOP_RUNTIME_VERSION,
    }


def install_claude_hooks(args: argparse.Namespace, dry_run: bool) -> None:
    """Install Claude Code hooks and merge settings.local.json."""

    if args.user:
        dest_hooks = Path.home() / ".claude" / "hooks"
        settings_file = Path.home() / ".claude" / "settings.local.json"
    else:
        assert args.target is not None
        dest_hooks = args.target / "hooks"
        settings_file = args.target / ".claude" / "settings.local.json"

    if dry_run:
        info(f"[Claude Code] hooks/ -> {dest_hooks}/")
        info(f"[Claude Code] merge hook config -> {settings_file}")
        return

    count = copy_hook_scripts(dest_hooks)
    info(f"[Claude Code] Installed {count} Python hooks to {dest_hooks}")

    # Merge hook settings into settings.local.json
    settings_file.parent.mkdir(parents=True, exist_ok=True)

    existing: dict = {}
    if settings_file.exists():
        try:
            existing = json.loads(settings_file.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            warn(f"Could not parse {settings_file}; overwriting with fresh hook config.")
            existing = {}

    merged = deep_merge(existing, HOOK_SETTINGS_TEMPLATE)
    settings_file.write_text(
        json.dumps(merged, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    info(f"[Claude Code] Hook config merged into {settings_file}")


def build_codex_hook_config(dest_hooks: Path) -> dict:
    """Build standalone Codex hooks.json with absolute cross-platform commands."""
    config = json.loads((SOURCE_HOOKS / "hooks.json").read_text(encoding="utf-8"))
    for groups in config.get("hooks", {}).values():
        for group in groups:
            for handler in group.get("hooks", []):
                command = handler.get("command", "")
                script_name = Path(command.rsplit("/", 1)[-1].rstrip('"')).name
                if not script_name.endswith(".py"):
                    continue
                script_path = dest_hooks / script_name
                handler["command"] = f'python3 "{script_path}"'
                handler["commandWindows"] = f'py -3 "{script_path}"'
                handler.pop("async", None)
    return config


def merge_codex_hook_config(existing: dict, harness: dict, dest_hooks: Path) -> dict:
    """Preserve unrelated hooks while replacing a previous Harness installation."""
    merged = existing.copy() if isinstance(existing, dict) else {}
    merged.setdefault("description", "Codex lifecycle hooks.")
    merged_hooks = merged.setdefault("hooks", {})
    if not isinstance(merged_hooks, dict):
        merged_hooks = {}
        merged["hooks"] = merged_hooks
    harness_names = {path.name for path in SOURCE_HOOKS.glob("*.py")}
    dest_text = str(dest_hooks)
    for event, new_groups in harness.get("hooks", {}).items():
        old_groups = merged_hooks.get(event, [])
        if not isinstance(old_groups, list):
            old_groups = []
        retained = []
        for group in old_groups:
            handlers = group.get("hooks", []) if isinstance(group, dict) else []
            commands = [
                handler.get("command", "")
                for handler in handlers
                if isinstance(handler, dict)
            ]
            is_harness = any(
                dest_text in command
                or any(name in command for name in harness_names)
                for command in commands
            )
            if not is_harness:
                retained.append(group)
        merged_hooks[event] = retained + new_groups
    return merged


def install_codex_hooks(args: argparse.Namespace, dry_run: bool) -> None:
    """Install hooks into Codex's user or trusted-project config layer."""
    if args.user:
        codex_root = Path.home() / ".codex"
    else:
        assert args.target is not None
        codex_root = args.target / ".codex"
    dest_hooks = codex_root / "hooks"
    config_file = codex_root / "hooks.json"

    if dry_run:
        info(f"[Codex] Python hooks -> {dest_hooks}/")
        info(f"[Codex] hook config -> {config_file}")
        return

    count = copy_hook_scripts(dest_hooks)
    config_file.parent.mkdir(parents=True, exist_ok=True)
    existing: dict = {}
    if config_file.exists():
        try:
            existing = json.loads(config_file.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            warn(f"Could not parse {config_file}; replacing it with Harness hook config.")
    harness_config = build_codex_hook_config(dest_hooks)
    merged_config = merge_codex_hook_config(existing, harness_config, dest_hooks)
    config_file.write_text(
        json.dumps(merged_config, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    info(f"[Codex] Installed {count} Python hooks to {dest_hooks}")
    info(f"[Codex] Hook config written to {config_file}")
    if not args.user:
        info("[Codex] Trust this project and review the hook definitions with /hooks.")


# ---- summary ------------------------------------------------------------

def print_summary(
    args: argparse.Namespace,
    platform_roots: dict[str, Path],
) -> None:
    if args.dry_run:
        print()
        print("=" * 44)
        print("  DRY-RUN complete (no changes made).")
        print("  Re-run without --dry-run to install.")
        print("=" * 44)
        return

    print()
    print("=" * 44)
    print("  Installation complete")
    print("=" * 44)
    for plat, root in platform_roots.items():
        cfg = PLATFORM_CONFIG[plat]
        label = cfg["label"]
        print(f"  {label:12}  {root}")
        if SOURCE_AGENTS.is_dir() and plat == PLATFORM_CLAUDE:
            if args.user:
                agents_root = cfg["user_agents"]
            else:
                assert args.target is not None
                agents_root = args.target / cfg["project_agents"]
            print(f"  {label:12}  {agents_root}  (agents)")
    if not args.user and args.target is not None:
        print(f"  {'Pipeline':12}  {args.target / 'pipeline'}")
    print()
    print("  To start using Harness:")
    for plat in platform_roots:
        label = PLATFORM_CONFIG[plat]["label"]
        hint = PLATFORM_CONFIG[plat]["invoke_hint"]
        print(f"    {label:12}  {hint}")
    print()
    print("  Tip: re-run this script anytime to update to the latest skills.")
    print("=" * 44)


# ---- main ---------------------------------------------------------------

def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)

    platform_roots = get_platform_roots(args)
    skill_list = get_skill_list(args)
    dry_run = args.dry_run

    confirm_or_exit(args, skill_list, platform_roots)

    print()
    print("=== Installing Harness Multi-Agent Skills ===")
    print()

    try:
        install_machine_layer(
            sys.executable,
            break_system_packages=args.break_system_packages,
            user=args.user,
            dry_run=dry_run,
        )
    except InstallError as exc:
        error(str(exc))

    install_skills(args, skill_list, platform_roots, dry_run)
    install_agent_templates(args, platform_roots, dry_run, skill_list)
    install_hooks(args, platform_roots, dry_run)
    install_pipeline(args, dry_run)

    print_summary(args, platform_roots)


if __name__ == "__main__":
    main()
