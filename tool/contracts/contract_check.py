"""Compare the API the application serves with the contract copy in docs/api.

Usage: python -m tool.contracts.contract_check check|diff

check  compares only the operations the application implements; exits 1 on a breaking
       difference or on a served operation the contract lacks.
diff   prints the full oasdiff changelog between the contract and the served API; differences
       never change the exit code.

Exit code 2 means the comparison could not run (missing or stale contract copy, Docker, oasdiff).
The CONTRACTS_DIR environment variable names the contracts folder used to detect a stale copy.
"""

import copy
import os
import shutil
import subprocess
import sys
import tempfile
import traceback
import uuid
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from tool.contracts.contract_exclusions import SKIPPED_OPERATIONS, WEBSOCKET_OPERATIONS
from tool.contracts.sync_contract import (
    CONTRACT_FILE_NAME,
    ContractsFolderUnreachableError,
    ContractSyncError,
    build_contract_copy,
    parse_openapi_document,
)

CONTRACT_PATH = Path(__file__).resolve().parents[2] / "docs" / "api" / CONTRACT_FILE_NAME
CONTRACTS_DIR_VARIABLE = "CONTRACTS_DIR"
CI_VARIABLE = "CI"
OASDIFF_TIMEOUT_SECONDS = 120
OASDIFF_IMAGE = "tufin/oasdiff:v1.39.0"
HTTP_METHODS = frozenset({"get", "put", "post", "delete", "options", "head", "patch", "trace"})

_BASE_FILE_NAME = "contract.yaml"
_REVISION_FILE_NAME = "served.yaml"
_MOUNT_POINT = "/contract"
_REFERENCE_PREFIX = "#/components/"

Schema = dict[str, Any]


class ContractToolError(Exception):
    pass


@dataclass(frozen=True, order=True)
class Operation:
    path: str
    method: str

    def describe(self) -> str:
        return f"{self.method.upper()} {self.path}"


@dataclass(frozen=True)
class ComparisonPlan:
    compared: tuple[Operation, ...]
    skipped: tuple[Operation, ...]
    unplanned: tuple[Operation, ...]
    base: Schema
    revision: Schema


@dataclass(frozen=True)
class OasdiffResult:
    exit_code: int
    output: str


@dataclass(frozen=True)
class WebSocketPlan:
    """Served WebSocket handshakes against the contract's GET operations of the same path."""

    compared: tuple[Operation, ...] = ()
    unplanned: tuple[Operation, ...] = ()
    undeclared: tuple[Operation, ...] = ()
    not_served: tuple[Operation, ...] = ()

    @property
    def passed(self) -> bool:
        return not (self.unplanned or self.undeclared or self.not_served)


@dataclass(frozen=True)
class CheckReport:
    plan: ComparisonPlan
    breaking: OasdiffResult | None
    websockets: WebSocketPlan = WebSocketPlan()

    @property
    def passed(self) -> bool:
        has_breaking_difference = self.breaking is not None and self.breaking.exit_code != 0
        return not self.plan.unplanned and not has_breaking_difference and self.websockets.passed


class _PlainDumper(yaml.SafeDumper):
    def ignore_aliases(self, data: Any) -> bool:
        return True


def path_template(path: str) -> str:
    return "/".join(
        "{}" if segment.startswith("{") and segment.endswith("}") else segment
        for segment in path.split("/")
    )


def operations(schema: Mapping[str, Any]) -> list[Operation]:
    return sorted(
        Operation(path=path, method=method)
        for path, path_item in (schema.get("paths") or {}).items()
        if isinstance(path_item, Mapping)
        for method in path_item
        if method in HTTP_METHODS
    )


def _skipped_keys(skipped_operations: Iterable[tuple[str, str]]) -> set[tuple[str, str]]:
    return {(method.lower(), path) for method, path in skipped_operations}


def unused_skips(
    schema: Mapping[str, Any],
    skipped_operations: Iterable[tuple[str, str]],
) -> list[tuple[str, str]]:
    served = {(operation.method, operation.path) for operation in operations(schema)}
    return [
        (method, path)
        for method, path in skipped_operations
        if (method.lower(), path) not in served
    ]


def _references(node: Any) -> Iterator[str]:
    if isinstance(node, Mapping):
        reference = node.get("$ref")
        if isinstance(reference, str):
            yield reference
        for value in node.values():
            yield from _references(value)
    elif isinstance(node, list):
        for value in node:
            yield from _references(value)


def _security_scheme_names(schema: Mapping[str, Any], paths: Mapping[str, Any]) -> set[str]:
    requirements: list[Any] = list(schema.get("security") or [])
    for path_item in paths.values():
        for method, operation in path_item.items():
            if method in HTTP_METHODS and isinstance(operation, Mapping):
                requirements.extend(operation.get("security") or [])
    return {name for requirement in requirements for name in requirement}


def _referenced_components(schema: Mapping[str, Any], paths: Mapping[str, Any]) -> Schema:
    components: Mapping[str, Any] = schema.get("components") or {}
    kept: dict[str, dict[str, Any]] = {}
    pending = list(_references(paths))
    pending.extend(
        f"{_REFERENCE_PREFIX}securitySchemes/{name}"
        for name in sorted(_security_scheme_names(schema, paths))
        if name in (components.get("securitySchemes") or {})
    )
    while pending:
        reference = pending.pop()
        if not reference.startswith(_REFERENCE_PREFIX):
            continue
        section, _, name = reference[len(_REFERENCE_PREFIX) :].partition("/")
        name = name.split("/", 1)[0].replace("~1", "/").replace("~0", "~")
        if name in kept.get(section, {}):
            continue
        definition = (components.get(section) or {}).get(name)
        if definition is None:
            raise ContractToolError(f"unresolved reference {reference}")
        kept.setdefault(section, {})[name] = definition
        pending.extend(_references(definition))
    return {section: dict(sorted(entries.items())) for section, entries in sorted(kept.items())}


def prune(schema: Mapping[str, Any], kept_operations: Iterable[Operation]) -> Schema:
    kept_methods: dict[str, set[str]] = {}
    for operation in kept_operations:
        kept_methods.setdefault(operation.path, set()).add(operation.method)
    paths = {
        path: {
            key: value
            for key, value in path_item.items()
            if key not in HTTP_METHODS or key in kept_methods[path]
        }
        for path, path_item in (schema.get("paths") or {}).items()
        if path in kept_methods
    }
    pruned = {
        key: value
        for key, value in schema.items()
        if key not in {"paths", "components", "tags", "servers", "webhooks"}
    }
    pruned["paths"] = paths
    pruned["components"] = _referenced_components(schema, paths)
    return copy.deepcopy(pruned)


def plan_comparison(
    contract: Mapping[str, Any],
    served: Mapping[str, Any],
    skipped_operations: Iterable[tuple[str, str]] = SKIPPED_OPERATIONS,
) -> ComparisonPlan:
    skipped_keys = _skipped_keys(skipped_operations)
    contract_operations = {
        (path_template(operation.path), operation.method): operation
        for operation in operations(contract)
    }
    compared: list[Operation] = []
    contract_side: list[Operation] = []
    skipped: list[Operation] = []
    unplanned: list[Operation] = []
    for operation in operations(served):
        if (operation.method, operation.path) in skipped_keys:
            skipped.append(operation)
            continue
        counterpart = contract_operations.get((path_template(operation.path), operation.method))
        if counterpart is None:
            unplanned.append(operation)
            continue
        compared.append(operation)
        contract_side.append(counterpart)
    return ComparisonPlan(
        compared=tuple(compared),
        skipped=tuple(skipped),
        unplanned=tuple(unplanned),
        base=prune(contract, contract_side),
        revision=prune(served, compared),
    )


def plan_websockets(
    contract: Mapping[str, Any],
    served_paths: Iterable[str],
    declared: Iterable[tuple[str, str]] = WEBSOCKET_OPERATIONS,
) -> WebSocketPlan:
    """A served WebSocket route is compared when the contract has a GET operation for its path and
    it is declared in WEBSOCKET_OPERATIONS; a declared one must be served."""
    contract_gets = {
        path_template(operation.path)
        for operation in operations(contract)
        if operation.method == "get"
    }
    declared_paths = {path for method, path in declared if method.upper() == "GET"}
    served = sorted(set(served_paths))
    compared: list[Operation] = []
    unplanned: list[Operation] = []
    undeclared: list[Operation] = []
    for path in served:
        operation = Operation(path=path, method="get")
        if path_template(path) not in contract_gets:
            unplanned.append(operation)
        elif path not in declared_paths:
            undeclared.append(operation)
        else:
            compared.append(operation)
    not_served = [
        Operation(path=path, method="get") for path in sorted(declared_paths - set(served))
    ]
    return WebSocketPlan(
        compared=tuple(compared),
        unplanned=tuple(unplanned),
        undeclared=tuple(undeclared),
        not_served=tuple(not_served),
    )


def require_contract_copy(contract_path: Path | None = None) -> Path:
    contract_path = contract_path or CONTRACT_PATH
    if not contract_path.is_file():
        raise ContractToolError(
            f"the contract copy {contract_path} is missing. Run 'make contract-sync'."
        )
    return contract_path


def load_contract(contract_path: Path | None = None) -> Schema:
    contract_path = require_contract_copy(contract_path)
    try:
        return parse_openapi_document(contract_path.read_bytes())
    except OSError as exc:
        raise ContractToolError(f"cannot read the contract copy {contract_path}: {exc}") from exc
    except ContractSyncError as exc:
        raise ContractToolError(
            f"the contract copy {contract_path} is {exc}. Run 'make contract-sync'."
        ) from exc


def contracts_dir_from_environment() -> Path | None:
    configured = os.environ.get(CONTRACTS_DIR_VARIABLE, "").strip()
    return Path(configured) if configured else None


def verify_contract_copy(contracts_dir: Path | None, copy_dir: Path | None = None) -> str:
    copy_dir = copy_dir or CONTRACT_PATH.parent
    try:
        expected = build_contract_copy(contracts_dir)
    except ContractsFolderUnreachableError as exc:
        if not os.environ.get(CI_VARIABLE):
            raise ContractToolError(
                f"the contracts folder {contracts_dir or '(not set)'} is not reachable, so the "
                f"contract copy cannot be verified. Set {CONTRACTS_DIR_VARIABLE} to the "
                "contracts folder of the Kezin docs repository "
                f"(for example make contract-check {CONTRACTS_DIR_VARIABLE}=<path>). "
                "Only CI, where the contracts live in another repository, skips this check."
            ) from exc
        return (
            f"Contract copy freshness not verified: the contracts folder "
            f"{contracts_dir or '(not set)'} is not reachable."
        )
    except ContractSyncError as exc:
        raise ContractToolError(f"cannot verify the contract copy: {exc}") from exc
    stale = []
    for file_name, content in expected.items():
        copy_path = copy_dir / file_name
        try:
            is_current = copy_path.read_bytes() == content
        except OSError:
            is_current = False
        if not is_current:
            stale.append(file_name)
    if stale:
        raise ContractToolError(
            f"{', '.join(stale)} in {copy_dir} differ from the contracts folder {contracts_dir}. "
            "Run 'make contract-sync'."
        )
    return f"Contract copy matches the contracts folder {contracts_dir}."


def served_schema() -> Schema:
    from app.main import create_app

    return create_app().openapi()


def served_websocket_paths() -> list[str]:
    """The WebSocket routes of the application, which OpenAPI does not list."""
    from fastapi.routing import APIWebSocketRoute, iter_route_contexts

    from app.main import create_app

    return sorted(
        str(context.path)
        for context in iter_route_contexts(list(create_app().routes))
        if isinstance(context.original_route, APIWebSocketRoute)
    )


def _write_schema(target: Path, schema: Mapping[str, Any] | Path) -> None:
    if isinstance(schema, Path):
        shutil.copyfile(schema, target)
    else:
        with target.open("w", encoding="utf-8") as stream:
            yaml.dump(
                dict(schema), stream, Dumper=_PlainDumper, sort_keys=False, allow_unicode=True
            )
    target.chmod(0o644)


def _remove_container(container_name: str) -> None:
    try:
        subprocess.run(
            ["docker", "rm", "--force", container_name],
            capture_output=True,
            check=False,
            timeout=OASDIFF_TIMEOUT_SECONDS,
        )
    except OSError, subprocess.TimeoutExpired:
        return


def run_oasdiff(
    command: Sequence[str],
    base: Mapping[str, Any] | Path,
    revision: Mapping[str, Any],
) -> OasdiffResult:
    with tempfile.TemporaryDirectory(prefix="contract-check-") as directory:
        workspace = Path(directory)
        workspace.chmod(0o755)
        container_name = f"contract-check-{uuid.uuid4().hex}"
        _write_schema(workspace / _BASE_FILE_NAME, base)
        _write_schema(workspace / _REVISION_FILE_NAME, revision)
        try:
            completed = subprocess.run(
                [
                    "docker",
                    "run",
                    "--rm",
                    "--pull",
                    "never",
                    "--name",
                    container_name,
                    "--network",
                    "none",
                    "--volume",
                    f"{workspace}:{_MOUNT_POINT}:ro",
                    OASDIFF_IMAGE,
                    *command,
                    f"{_MOUNT_POINT}/{_BASE_FILE_NAME}",
                    f"{_MOUNT_POINT}/{_REVISION_FILE_NAME}",
                    "--allow-external-refs=false",
                    "--flatten-params",
                    "--color",
                    "never",
                ],
                capture_output=True,
                text=True,
                check=False,
                timeout=OASDIFF_TIMEOUT_SECONDS,
            )
        except subprocess.TimeoutExpired as exc:
            _remove_container(container_name)
            raise ContractToolError(
                f"oasdiff ({OASDIFF_IMAGE}) did not finish in {OASDIFF_TIMEOUT_SECONDS} seconds"
            ) from exc
        except OSError as exc:
            raise ContractToolError(f"cannot start Docker to run {OASDIFF_IMAGE}: {exc}") from exc
    if completed.returncode not in (0, 1) or (completed.returncode == 1 and not completed.stdout):
        raise ContractToolError(
            f"oasdiff ({OASDIFF_IMAGE}) could not compare the schemas "
            f"(exit {completed.returncode}): {completed.stderr.strip() or completed.stdout.strip()}. "
            f"If the image is missing, run 'docker pull {OASDIFF_IMAGE}'."
        )
    return OasdiffResult(exit_code=completed.returncode, output=completed.stdout)


def check_contract(
    contract: Mapping[str, Any],
    served: Mapping[str, Any],
    skipped_operations: Iterable[tuple[str, str]] = SKIPPED_OPERATIONS,
    websocket_paths: Iterable[str] | None = None,
    websocket_operations: Iterable[tuple[str, str]] = WEBSOCKET_OPERATIONS,
) -> CheckReport:
    plan = plan_comparison(contract, served, skipped_operations)
    websockets = (
        WebSocketPlan()
        if websocket_paths is None
        else plan_websockets(contract, websocket_paths, websocket_operations)
    )
    if not plan.compared:
        return CheckReport(plan=plan, breaking=None, websockets=websockets)
    breaking = run_oasdiff(("breaking", "--fail-on", "ERR"), plan.base, plan.revision)
    return CheckReport(plan=plan, breaking=breaking, websockets=websockets)


def render_report(report: CheckReport) -> str:
    plan = report.plan
    lines = [
        f"Contract check: compared {len(plan.compared)}, skipped {len(plan.skipped)}, "
        f"missing from the contract {len(plan.unplanned)}."
    ]
    lines.extend(f"  compared: {operation.describe()}" for operation in plan.compared)
    lines.extend(f"  skipped: {operation.describe()}" for operation in plan.skipped)
    websockets = report.websockets
    lines.extend(f"  compared (WebSocket): {item.describe()}" for item in websockets.compared)
    if websockets.unplanned:
        lines.append("Served WebSocket routes the contract does not have:")
        lines.extend(f"  {item.describe()}" for item in websockets.unplanned)
    if websockets.undeclared:
        lines.append("Served WebSocket routes missing from WEBSOCKET_OPERATIONS:")
        lines.extend(f"  {item.describe()}" for item in websockets.undeclared)
    if websockets.not_served:
        lines.append("WEBSOCKET_OPERATIONS entries the application does not serve:")
        lines.extend(f"  {item.describe()}" for item in websockets.not_served)
    if plan.unplanned:
        lines.append("Served operations the contract does not have:")
        lines.extend(f"  {operation.describe()}" for operation in plan.unplanned)
    if report.breaking is not None and report.breaking.output.strip():
        lines.append("oasdiff breaking (contract -> served API):")
        lines.append(report.breaking.output.rstrip())
    lines.append("Contract check passed." if report.passed else "Contract check failed.")
    return "\n".join(lines)


def run_check() -> int:
    print(verify_contract_copy(contracts_dir_from_environment()))
    report = check_contract(
        load_contract(), served_schema(), websocket_paths=served_websocket_paths()
    )
    print(render_report(report))
    return 0 if report.passed else 1


def run_diff() -> int:
    changelog = run_oasdiff(("changelog",), require_contract_copy(), served_schema())
    print(changelog.output.rstrip() or "No differences between the contract and the served API.")
    return 0


def main(arguments: list[str]) -> int:
    commands = {"check": run_check, "diff": run_diff}
    if len(arguments) != 1 or arguments[0] not in commands:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        return commands[arguments[0]]()
    except ContractToolError as exc:
        print(f"Contract {arguments[0]} failed: {exc}", file=sys.stderr)
        return 2
    except Exception:
        traceback.print_exc()
        print(f"Contract {arguments[0]} failed on an unexpected error.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
