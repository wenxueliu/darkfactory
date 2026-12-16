"""Load and validate framework-neutral definitions from YAML."""

from __future__ import annotations

import re
import shlex
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Mapping

import yaml

from .errors import DefinitionError
from .models import (
    AdapterBinding,
    AdapterSpec,
    CapabilityContract,
    CheckBinding,
    CheckContract,
    Finding,
    Rule,
    RulePack,
    Waiver,
    Workflow,
    WorkflowNode,
)


ID_PATTERN = re.compile(r"^[a-z][a-z0-9_.-]*$")
RULE_ID_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]*$")
CHECK_REF_PATTERN = re.compile(r"^[a-z][a-z0-9_.-]*@[1-9][0-9]*$")
REF_PATTERN = re.compile(r"^[a-z][a-z0-9_.-]*@[1-9][0-9]*$")

CAPABILITY_KINDS = {
    "propose",
    "validate",
    "execute",
    "review",
    "approve",
    "derive",
}
RULE_SEVERITIES = {"error", "warning", "info", "fatal"}
FINDING_STATUSES = {"pass", "fail"}
ADAPTER_TYPES = {"command", "script", "skill", "model", "review", "human"}
CHECK_KINDS = {"builtin", "script", "model", "review", "human"}
BUILTIN_DIR = Path(__file__).resolve().parent / "builtin"


def _read_yaml(path: Path) -> Any:
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise DefinitionError(f"Cannot read {path}: {exc}") from exc
    except yaml.YAMLError as exc:
        raise DefinitionError(f"Invalid YAML in {path}: {exc}") from exc


def _definition_files(path: Path) -> list[Path]:
    if not path.exists():
        raise DefinitionError(f"Definition path does not exist: {path}")
    if path.is_dir():
        files = sorted(
            child for child in path.rglob("*")
            if child.is_file() and child.suffix in {".yaml", ".yml"}
        )
        if not files:
            raise DefinitionError(f"No YAML definition files found under {path}")
        return files
    return [path]


def _records(path: Path, collection_key: str) -> list[tuple[Mapping[str, Any], Path]]:
    data = _read_yaml(path)
    if isinstance(data, list):
        records = data
    elif isinstance(data, Mapping) and collection_key in data:
        records = data[collection_key]
        if not isinstance(records, list):
            raise DefinitionError(
                f"{path}: {collection_key} must be a list"
            )
    elif isinstance(data, Mapping) and "id" in data:
        records = [data]
    else:
        raise DefinitionError(
            f"{path}: expected a '{collection_key}' list or a single record with an id"
        )
    records = [record for record in records if record is not None]
    if not records:
        raise DefinitionError(f"{path}: no records found")
    for index, record in enumerate(records):
        if not isinstance(record, Mapping):
            raise DefinitionError(
                f"{path}: record {index} must be a mapping"
            )
    return [(record, path) for record in records]


def _required_string(raw: Mapping[str, Any], key: str, source: Path) -> str:
    value = raw.get(key)
    if not isinstance(value, str) or not value.strip():
        raise DefinitionError(f"{source}: requires a non-empty {key}")
    return value.strip()


def _optional_string(raw: Mapping[str, Any], key: str, source: Path, default: str = "") -> str:
    value = raw.get(key, default)
    if value is None:
        return default
    if not isinstance(value, str):
        raise DefinitionError(f"{source}: {key} must be a string")
    return value


def _required_int(raw: Mapping[str, Any], key: str, source: Path) -> int:
    value = raw.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise DefinitionError(f"{source}: {key} must be a positive integer")
    return value


def _optional_mapping(raw: Mapping[str, Any], key: str, source: Path) -> Mapping[str, Any]:
    value = raw.get(key, {})
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise DefinitionError(f"{source}: {key} must be a mapping")
    return dict(value)


def _string_list(value: Any, key: str, source: Path) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or any(
        not isinstance(item, str) or not item.strip() for item in value
    ):
        raise DefinitionError(f"{source}: {key} must be a list of non-empty strings")
    return tuple(item.strip() for item in value)


def _validate_ref(value: str, key: str, source: Path) -> str:
    if not REF_PATTERN.match(value):
        raise DefinitionError(
            f"{source}: {key} must use '<id>@<version>', for example design.service@1"
        )
    return value


def _parse_capability(raw: Mapping[str, Any], source: Path) -> CapabilityContract:
    identifier = _required_string(raw, "id", source)
    if not ID_PATTERN.match(identifier):
        raise DefinitionError(f"{source}: capability id must match {ID_PATTERN.pattern}")
    version = _required_int(raw, "version", source)
    kind = _required_string(raw, "kind", source)
    if kind not in CAPABILITY_KINDS:
        raise DefinitionError(
            f"{source}: capability kind must be one of {sorted(CAPABILITY_KINDS)}"
        )
    title = _required_string(raw, "title", source)
    evidence = _string_list(raw.get("evidence"), "evidence", source)
    permissions = _string_list(raw.get("permissions"), "permissions", source)
    idempotent = raw.get("idempotent", False)
    if not isinstance(idempotent, bool):
        raise DefinitionError(f"{source}: idempotent must be a boolean")
    return CapabilityContract(
        id=identifier,
        version=version,
        kind=kind,
        title=title,
        description=_optional_string(raw, "description", source),
        inputs=_optional_mapping(raw, "inputs", source),
        outputs=_optional_mapping(raw, "outputs", source),
        evidence=evidence,
        permissions=permissions,
        idempotent=idempotent,
    )


def load_capabilities(path: str | Path) -> dict[str, CapabilityContract]:
    """Load capability contracts from a YAML file or a definition directory."""
    source = Path(path).resolve()
    capabilities: dict[str, CapabilityContract] = {}
    for file_path in _definition_files(source):
        for raw, record_source in _records(file_path, "capabilities"):
            contract = _parse_capability(raw, record_source)
            if contract.ref in capabilities:
                raise DefinitionError(f"Duplicate capability contract: {contract.ref}")
            capabilities[contract.ref] = contract
    return capabilities


def _parse_node(raw: Mapping[str, Any], source: Path) -> WorkflowNode:
    allowed = {
        "id",
        "uses",
        "needs",
        "with",
        "title",
        "instruction",
        "capabilities",
        "output",
        "human",
        "retry",
        "checks",
        "max_returns",
    }
    unknown = set(raw) - allowed
    if unknown:
        raise DefinitionError(
            f"{source}: unsupported workflow node fields: {sorted(unknown)}"
        )
    identifier = _required_string(raw, "id", source)
    if not ID_PATTERN.match(identifier):
        raise DefinitionError(f"{source}: node id must match {ID_PATTERN.pattern}")
    uses = _optional_string(raw, "uses", source)
    if uses:
        uses = _validate_ref(uses, "uses", source)
    capabilities = _string_list(raw.get("capabilities"), "capabilities", source)
    for capability in capabilities:
        _validate_ref(capability, "capabilities", source)
    needs = _string_list(raw.get("needs"), "needs", source)
    if "with" in raw and raw["with"] is not None and not isinstance(raw["with"], Mapping):
        raise DefinitionError(f"{source}: with must be a mapping")
    inputs = dict(raw.get("with") or {})
    title = _optional_string(raw, "title", source)
    instruction = _optional_string(raw, "instruction", source)
    output_value = raw.get("output")
    if output_value is not None and not isinstance(output_value, str):
        raise DefinitionError(f"{source}: output must be a string")
    output = output_value or None
    human = raw.get("human", False)
    if not isinstance(human, bool):
        raise DefinitionError(f"{source}: human must be a boolean")
    retry = _optional_mapping(raw, "retry", source)
    raw_checks = raw.get("checks")
    checks: list[Mapping[str, Any]] = []
    if raw_checks is not None:
        if not isinstance(raw_checks, list):
            raise DefinitionError(f"{source}: checks must be a list")
        for index, check in enumerate(raw_checks):
            if not isinstance(check, Mapping):
                raise DefinitionError(f"{source}: checks[{index}] must be a mapping")
            check_kind = check.get("kind")
            if check_kind not in {"command", "judgment"}:
                raise DefinitionError(
                    f"{source}: checks[{index}].kind must be command or judgment"
                )
            if check_kind == "command" and not isinstance(check.get("run"), str):
                raise DefinitionError(f"{source}: command check requires run")
            if check_kind == "judgment" and not isinstance(
                check.get("rubric"), str
            ):
                raise DefinitionError(f"{source}: judgment check requires rubric")
            checks.append(dict(check))
    max_returns = raw.get("max_returns")
    if max_returns is not None and (
        isinstance(max_returns, bool) or not isinstance(max_returns, int) or max_returns < 1
    ):
        raise DefinitionError(f"{source}: max_returns must be a positive integer")
    if not uses and not capabilities and not instruction and not checks:
        raise DefinitionError(
            f"{source}: node {identifier} needs uses, capabilities, instruction, or checks"
        )
    return WorkflowNode(
        id=identifier,
        uses=uses,
        needs=needs,
        inputs=inputs,
        title=title,
        instruction=instruction,
        capabilities=capabilities,
        output=output,
        human=human,
        retry=retry,
        checks=tuple(checks),
        max_returns=max_returns,
    )


def _parse_workflow(raw: Mapping[str, Any], source: Path) -> Workflow:
    api_version = raw.get("apiVersion")
    if api_version is not None and api_version != "closed_loop.flow/v1":
        raise DefinitionError(
            f"{source}: apiVersion must be closed_loop.flow/v1, got {api_version!r}"
        )
    kind = raw.get("kind")
    if kind is not None and kind != "Flow":
        raise DefinitionError(f"{source}: kind must be Flow, got {kind!r}")
    identifier = _required_string(raw, "id", source)
    if not ID_PATTERN.match(identifier):
        raise DefinitionError(f"{source}: workflow id must match {ID_PATTERN.pattern}")
    version = _required_int(raw, "version", source)
    nodes_raw = raw.get("nodes")
    if not isinstance(nodes_raw, list) or not nodes_raw:
        raise DefinitionError(f"{source}: workflow requires a non-empty nodes list")
    nodes: list[WorkflowNode] = []
    seen: set[str] = set()
    for item in nodes_raw:
        if not isinstance(item, Mapping):
            raise DefinitionError(f"{source}: each workflow node must be a mapping")
        node = _parse_node(item, source)
        if node.id in seen:
            raise DefinitionError(f"{source}: duplicate workflow node id {node.id}")
        seen.add(node.id)
        nodes.append(node)
    owner = _optional_string(raw, "owner", source)
    if owner:
        _validate_ref(owner, "owner", source)
    return Workflow(
        id=identifier,
        version=version,
        title=_optional_string(raw, "title", source, default=identifier),
        nodes=tuple(nodes),
        description=_optional_string(raw, "description", source),
        stage=_optional_string(raw, "stage", source),
        owner=owner,
        consumes=_string_list(raw.get("consumes"), "consumes", source),
        produces=_string_list(raw.get("produces"), "produces", source),
        gates=_string_list(raw.get("gates"), "gates", source),
        human_gates=_string_list(raw.get("human_gates"), "human_gates", source),
        params=_optional_mapping(raw, "params", source),
    )


def load_workflows(path: str | Path) -> dict[str, Workflow]:
    """Load workflows keyed by ``<id>@<version>``."""
    source = Path(path).resolve()
    workflows: dict[str, Workflow] = {}
    for file_path in _definition_files(source):
        for raw, record_source in _records(file_path, "workflows"):
            workflow = _parse_workflow(raw, record_source)
            key = f"{workflow.id}@{workflow.version}"
            if key in workflows:
                raise DefinitionError(f"Duplicate workflow: {key}")
            workflows[key] = workflow
    return workflows


def _parse_adapter(raw: Any, source: Path) -> AdapterSpec:
    if not isinstance(raw, Mapping):
        raise DefinitionError(f"{source}: adapter must be a mapping")
    adapter_type = _required_string(raw, "type", source)
    if adapter_type not in ADAPTER_TYPES:
        raise DefinitionError(
            f"{source}: adapter type must be one of {sorted(ADAPTER_TYPES)}"
        )
    name = raw.get("name")
    if name is not None and (not isinstance(name, str) or not name.strip()):
        raise DefinitionError(f"{source}: adapter name must be a non-empty string")
    command_value = raw.get("command")
    command: tuple[str, ...] = ()
    if command_value is not None:
        if isinstance(command_value, str):
            command = tuple(shlex.split(command_value))
        elif isinstance(command_value, list) and all(
            isinstance(item, str) and item for item in command_value
        ):
            command = tuple(command_value)
        else:
            raise DefinitionError(
                f"{source}: adapter command must be a string or a list of non-empty strings"
            )
    timeout = raw.get("timeout_seconds")
    if timeout is not None and (
        isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0
    ):
        raise DefinitionError(f"{source}: adapter timeout_seconds must be positive")
    if adapter_type in {"command", "script"} and not command:
        raise DefinitionError(f"{source}: command adapter requires command")
    if adapter_type == "skill" and not name:
        raise DefinitionError(f"{source}: skill adapter requires name")
    known = {"type", "name", "command", "timeout_seconds"}
    options = {key: value for key, value in raw.items() if key not in known}
    return AdapterSpec(
        type=adapter_type,
        name=name.strip() if isinstance(name, str) else None,
        command=command,
        timeout_seconds=float(timeout) if timeout is not None else None,
        options=options,
    )


def load_bindings(path: str | Path) -> tuple[AdapterBinding, ...]:
    """Load deployment bindings, preserving their order."""
    source = Path(path).resolve()
    bindings: list[AdapterBinding] = []
    for file_path in _definition_files(source):
        for raw, record_source in _records(file_path, "bindings"):
            if not isinstance(raw, Mapping):
                raise DefinitionError(f"{record_source}: binding must be a mapping")
            capability = _required_string(raw, "capability", record_source)
            _validate_ref(capability, "capability", record_source)
            adapter = _parse_adapter(raw.get("adapter"), record_source)
            bindings.append(AdapterBinding(capability=capability, adapter=adapter))
    return tuple(bindings)


def _parse_rule(raw: Mapping[str, Any], source: Path) -> Rule:
    allowed = {
        "id",
        "statement",
        "severity",
        "applies_when",
        "evidence_slots",
        "verify",
        "guidance",
        "params",
    }
    unknown = set(raw) - allowed
    if unknown:
        raise DefinitionError(f"{source}: unsupported rule fields: {sorted(unknown)}")
    identifier = _required_string(raw, "id", source)
    if not RULE_ID_PATTERN.match(identifier):
        raise DefinitionError(f"{source}: rule id must match {RULE_ID_PATTERN.pattern}")
    severity = raw.get("severity", "error")
    if not isinstance(severity, str) or severity not in RULE_SEVERITIES:
        raise DefinitionError(
            f"{source}: rule severity must be one of {sorted(RULE_SEVERITIES)}"
        )
    applies_when = _optional_mapping(raw, "applies_when", source)
    for key, value in applies_when.items():
        if isinstance(value, (list, tuple, dict, set)):
            if isinstance(value, dict):
                raise DefinitionError(
                    f"{source}: applies_when.{key} must be a scalar or a list of scalars"
                )
    evidence_slots = _string_list(raw.get("evidence_slots"), "evidence_slots", source)
    verify = _string_list(raw.get("verify"), "verify", source)
    for check in verify:
        if not CHECK_REF_PATTERN.match(check):
            raise DefinitionError(
                f"{source}: rule {identifier} verify entries must use '<id>@<version>'"
            )
    if not evidence_slots and not verify:
        raise DefinitionError(
            f"{source}: rule {identifier} needs evidence_slots or verify"
        )
    if "check.evidence@1" in verify and not evidence_slots:
        raise DefinitionError(
            f"{source}: rule {identifier} uses check.evidence@1 without evidence_slots"
        )
    params = _optional_mapping(raw, "params", source)
    return Rule(
        id=identifier,
        statement=_required_string(raw, "statement", source),
        severity=severity,
        applies_when=applies_when,
        evidence_slots=evidence_slots,
        verify=verify,
        guidance=_optional_string(raw, "guidance", source),
        params=params,
    )


def _parse_rule_pack(raw: Mapping[str, Any], source: Path) -> RulePack:
    identifier = _required_string(raw, "id", source)
    if not ID_PATTERN.match(identifier):
        raise DefinitionError(f"{source}: rule pack id must match {ID_PATTERN.pattern}")
    version = _required_int(raw, "version", source)
    rules_raw = raw.get("rules")
    if not isinstance(rules_raw, list) or not rules_raw:
        raise DefinitionError(f"{source}: rule pack requires a non-empty rules list")
    rules: list[Rule] = []
    seen: set[str] = set()
    for item in rules_raw:
        if not isinstance(item, Mapping):
            raise DefinitionError(f"{source}: each rule must be a mapping")
        rule = _parse_rule(item, source)
        if rule.id in seen:
            raise DefinitionError(f"{source}: duplicate rule id {rule.id}")
        seen.add(rule.id)
        rules.append(rule)
    applies_to = _string_list(raw.get("applies_to"), "applies_to", source)
    return RulePack(
        id=identifier,
        version=version,
        title=_optional_string(raw, "title", source, default=identifier),
        applies_to=applies_to,
        rules=tuple(rules),
    )


def load_rule_packs(path: str | Path) -> dict[str, RulePack]:
    """Load rule packs keyed by ``<id>@<version>``."""
    source = Path(path).resolve()
    packs: dict[str, RulePack] = {}
    for file_path in _definition_files(source):
        for raw, record_source in _records(file_path, "rule_packs"):
            pack = _parse_rule_pack(raw, record_source)
            if pack.ref in packs:
                raise DefinitionError(f"Duplicate rule pack: {pack.ref}")
            packs[pack.ref] = pack
    return packs


def load_builtin_rule_packs() -> dict[str, RulePack]:
    """Load the framework's built-in rule packs."""
    return load_rule_packs(BUILTIN_DIR / "rules")


def _parse_check_contract(raw: Mapping[str, Any], source: Path) -> CheckContract:
    identifier = _required_string(raw, "id", source)
    if not ID_PATTERN.match(identifier):
        raise DefinitionError(f"{source}: check id must match {ID_PATTERN.pattern}")
    version = _required_int(raw, "version", source)
    kind = _required_string(raw, "kind", source)
    if kind not in CHECK_KINDS:
        raise DefinitionError(
            f"{source}: check kind must be one of {sorted(CHECK_KINDS)}"
        )
    return CheckContract(
        id=identifier,
        version=version,
        kind=kind,
        title=_required_string(raw, "title", source),
        description=_optional_string(raw, "description", source),
    )


def load_check_bindings(path: str | Path) -> tuple[CheckBinding, ...]:
    """Load bindings from check contracts to concrete adapters."""
    source = Path(path).resolve()
    bindings: list[CheckBinding] = []
    for file_path in _definition_files(source):
        for raw, record_source in _records(file_path, "check_bindings"):
            if not isinstance(raw, Mapping):
                raise DefinitionError(f"{record_source}: check binding must be a mapping")
            contract = _required_string(raw, "contract", record_source)
            _validate_ref(contract, "contract", record_source)
            adapter = _parse_adapter(raw.get("adapter"), record_source)
            bindings.append(CheckBinding(contract=contract, adapter=adapter))
    return tuple(bindings)


def load_check_contracts(path: str | Path) -> dict[str, CheckContract]:
    """Load check contracts keyed by ``<id>@<version>``."""
    source = Path(path).resolve()
    contracts: dict[str, CheckContract] = {}
    for file_path in _definition_files(source):
        for raw, record_source in _records(file_path, "checks"):
            contract = _parse_check_contract(raw, record_source)
            if contract.ref in contracts:
                raise DefinitionError(f"Duplicate check contract: {contract.ref}")
            contracts[contract.ref] = contract
    return contracts


def load_builtin_check_contracts() -> dict[str, CheckContract]:
    """Load the framework's built-in check contracts."""
    return load_check_contracts(BUILTIN_DIR / "checks.yaml")


def load_data(path: str | Path) -> Any:
    """Load an arbitrary YAML/JSON data file for rule evaluation."""
    source = Path(path).resolve()
    if not source.exists():
        raise DefinitionError(f"Data path does not exist: {source}")
    if source.suffix == ".json":
        import json

        try:
            return json.loads(source.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise DefinitionError(f"Cannot read {source}: {exc}") from exc
    data = _read_yaml(source)
    return {} if data is None else data


def parse_datetime(value: Any, source: Path, key: str) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, date):
        parsed = datetime(value.year, value.month, value.day, 23, 59, 59)
    elif isinstance(value, str) and value.strip():
        text = value.strip()
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError as exc:
            raise DefinitionError(f"{source}: {key} must be an ISO 8601 date or datetime") from exc
    else:
        raise DefinitionError(f"{source}: {key} must be an ISO 8601 date or datetime")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def load_findings(path: str | Path) -> tuple[Finding, ...]:
    """Load check findings from a YAML file or list."""
    source = Path(path).resolve()
    findings: list[Finding] = []
    for raw, record_source in _records(source, "findings"):
        allowed = {"rule_id", "check", "status", "message", "evidence", "severity", "checker"}
        unknown = set(raw) - allowed
        if unknown:
            raise DefinitionError(f"{record_source}: unsupported finding fields: {sorted(unknown)}")
        rule_id = _required_string(raw, "rule_id", record_source)
        check = _required_string(raw, "check", record_source)
        status = _required_string(raw, "status", record_source)
        if status not in FINDING_STATUSES:
            raise DefinitionError(
                f"{record_source}: finding status must be one of {sorted(FINDING_STATUSES)}"
            )
        findings.append(
            Finding(
                rule_id=rule_id,
                check=check,
                status=status,
                message=_optional_string(raw, "message", record_source),
                evidence=_string_list(raw.get("evidence"), "evidence", record_source),
                severity=_optional_string(raw, "severity", record_source) or None,
                checker=_optional_string(raw, "checker", record_source) or None,
            )
        )
    return tuple(findings)


def load_waivers(path: str | Path) -> tuple[Waiver, ...]:
    """Load human-approved waivers from a YAML file or list."""
    source = Path(path).resolve()
    waivers: list[Waiver] = []
    for raw, record_source in _records(source, "waivers"):
        allowed = {"rule_id", "reason", "approved_by", "expires_at", "scope"}
        unknown = set(raw) - allowed
        if unknown:
            raise DefinitionError(f"{record_source}: unsupported waiver fields: {sorted(unknown)}")
        waivers.append(
            Waiver(
                rule_id=_required_string(raw, "rule_id", record_source),
                reason=_required_string(raw, "reason", record_source),
                approved_by=_required_string(raw, "approved_by", record_source),
                expires_at=parse_datetime(
                    raw.get("expires_at"), record_source, "expires_at"
                ),
                scope=_optional_string(raw, "scope", record_source) or None,
            )
        )
    return tuple(waivers)
