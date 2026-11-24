"""Copy the merged contract into docs/api and regenerate the error registry.

Usage: python -m tool.contracts.sync_contract <path to the contracts folder> [output folder]
"""

import contextlib
import os
import sys
from pathlib import Path
from typing import Any

import yaml

from tool.contracts.error_registry import (
    ErrorRegistrySourceError,
    parse_error_registry,
    render_error_registry,
)

DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[2] / "docs" / "api"
CONTRACT_FILE_NAME = "openapi.yaml"
ERROR_REGISTRY_FILE_NAME = "error-registry.json"
ERROR_REGISTRY_SOURCE = Path("data-model") / "_errors.md"
_STAGED_SUFFIX = ".tmp"


class ContractSyncError(Exception):
    pass


class ContractsFolderUnreachableError(ContractSyncError):
    pass


def parse_openapi_document(content: bytes) -> dict[str, Any]:
    loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
    try:
        document = yaml.load(content.decode("utf-8"), Loader=loader)
    except (UnicodeError, yaml.YAMLError) as exc:
        raise ContractSyncError(f"not readable as YAML: {exc}") from exc
    if (
        not isinstance(document, dict)
        or not isinstance(document.get("openapi"), str)
        or not isinstance(document.get("paths"), dict)
    ):
        raise ContractSyncError("not an OpenAPI document with 'openapi' and 'paths'")
    return document


def _read_source(contracts_dir: Path, relative_path: Path) -> bytes:
    source = contracts_dir / relative_path
    try:
        return source.read_bytes()
    except OSError as exc:
        raise ContractSyncError(f"cannot read {source}: {exc}") from exc


def build_contract_copy(contracts_dir: Path | None) -> dict[str, bytes]:
    if contracts_dir is None or not contracts_dir.is_dir():
        raise ContractsFolderUnreachableError(
            f"the contracts folder {contracts_dir or '(not set)'} is not reachable. A stand-alone "
            "clone of the backend keeps the committed copy in docs/api; run the sync from a "
            "checkout that sits inside the Kezin repository or pass CONTRACTS_DIR=<path to "
            "contracts>."
        )
    contract = _read_source(contracts_dir, Path(CONTRACT_FILE_NAME))
    try:
        parse_openapi_document(contract)
    except ContractSyncError as exc:
        raise ContractSyncError(f"{contracts_dir / CONTRACT_FILE_NAME} is {exc}") from exc
    registry_source = _read_source(contracts_dir, ERROR_REGISTRY_SOURCE)
    try:
        registry = parse_error_registry(registry_source.decode("utf-8"))
    except (UnicodeError, ErrorRegistrySourceError) as exc:
        raise ContractSyncError(
            f"cannot build the error registry from {contracts_dir / ERROR_REGISTRY_SOURCE}: {exc}"
        ) from exc
    return {
        CONTRACT_FILE_NAME: contract,
        ERROR_REGISTRY_FILE_NAME: render_error_registry(registry).encode("utf-8"),
    }


def sync_contract(contracts_dir: Path | None, output_dir: Path) -> None:
    outputs = build_contract_copy(contracts_dir)
    staged = {
        output_dir / file_name: output_dir / f"{file_name}{_STAGED_SUFFIX}" for file_name in outputs
    }
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        for target, staged_file in staged.items():
            staged_file.write_bytes(outputs[target.name])
        for target, staged_file in staged.items():
            os.replace(staged_file, target)
    except OSError as exc:
        raise ContractSyncError(f"cannot write the contract copy to {output_dir}: {exc}") from exc
    finally:
        for staged_file in staged.values():
            with contextlib.suppress(OSError):
                staged_file.unlink(missing_ok=True)


def main(arguments: list[str]) -> int:
    if not 1 <= len(arguments) <= 2:
        print(__doc__, file=sys.stderr)
        return 2
    contracts_dir = Path(arguments[0]) if arguments[0] else None
    output_dir = Path(arguments[1]) if len(arguments) == 2 else DEFAULT_OUTPUT_DIR
    try:
        sync_contract(contracts_dir, output_dir)
    except ContractSyncError as exc:
        print(f"Contract sync failed: {exc}", file=sys.stderr)
        return 1
    print(
        f"Synced {CONTRACT_FILE_NAME} and {ERROR_REGISTRY_FILE_NAME} "
        f"from {contracts_dir} to {output_dir}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
