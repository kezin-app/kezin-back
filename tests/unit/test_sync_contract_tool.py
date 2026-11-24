import json
import os
from pathlib import Path

import pytest

from tool.contracts import sync_contract as sync_tool
from tool.contracts.sync_contract import (
    ContractsFolderUnreachableError,
    ContractSyncError,
    build_contract_copy,
    main,
    parse_openapi_document,
    sync_contract,
)

CONTRACT_SOURCE = (
    b"openapi: 3.1.0\ninfo:\n  title: Synthetic   # trailing comment survives the copy\n"
    b"  version: 1.0.0\npaths:\n  /v1/widgets:\n    get:\n      responses: {}\n"
)
ERRORS_SOURCE = """# Error code registry

2 codes.

| code | HTTP | owner |
|---|---|---|
| WIDGET_NOT_FOUND | 404 | widgets |
| `FORBIDDEN` | 403 | common |
"""
PREVIOUS_CONTRACT = b"openapi: 3.1.0\npaths: {}\n"
PREVIOUS_REGISTRY = b'{"PREVIOUS": {"status": 400, "owner": "widgets"}}\n'


@pytest.fixture()
def contracts_dir(tmp_path: Path) -> Path:
    folder = tmp_path / "contracts"
    (folder / "data-model").mkdir(parents=True)
    (folder / "openapi.yaml").write_bytes(CONTRACT_SOURCE)
    (folder / "data-model" / "_errors.md").write_text(ERRORS_SOURCE, encoding="utf-8")
    return folder


@pytest.fixture()
def output_dir(tmp_path: Path) -> Path:
    folder = tmp_path / "docs" / "api"
    folder.mkdir(parents=True)
    (folder / "openapi.yaml").write_bytes(PREVIOUS_CONTRACT)
    (folder / "error-registry.json").write_bytes(PREVIOUS_REGISTRY)
    return folder


def _assert_outputs_untouched(output_dir: Path) -> None:
    assert (output_dir / "openapi.yaml").read_bytes() == PREVIOUS_CONTRACT
    assert (output_dir / "error-registry.json").read_bytes() == PREVIOUS_REGISTRY
    assert sorted(path.name for path in output_dir.iterdir()) == [
        "error-registry.json",
        "openapi.yaml",
    ]


def test_sync_copies_the_contract_byte_for_byte_and_writes_the_registry(
    contracts_dir: Path,
    output_dir: Path,
) -> None:
    sync_contract(contracts_dir, output_dir)

    assert (output_dir / "openapi.yaml").read_bytes() == CONTRACT_SOURCE
    assert json.loads((output_dir / "error-registry.json").read_text(encoding="utf-8")) == {
        "FORBIDDEN": {"status": 403, "owner": "common"},
        "WIDGET_NOT_FOUND": {"status": 404, "owner": "widgets"},
    }
    assert sorted(path.name for path in output_dir.iterdir()) == [
        "error-registry.json",
        "openapi.yaml",
    ]


def test_sync_creates_a_missing_output_folder(contracts_dir: Path, tmp_path: Path) -> None:
    output_dir = tmp_path / "fresh" / "api"

    sync_contract(contracts_dir, output_dir)

    assert (output_dir / "openapi.yaml").read_bytes() == CONTRACT_SOURCE
    assert build_contract_copy(contracts_dir) == {
        "openapi.yaml": CONTRACT_SOURCE,
        "error-registry.json": (output_dir / "error-registry.json").read_bytes(),
    }


@pytest.mark.parametrize("missing", [None, Path("/synthetic/missing/contracts")])
def test_unreachable_contracts_folder_is_reported(missing: Path | None, output_dir: Path) -> None:
    with pytest.raises(ContractsFolderUnreachableError, match="not reachable"):
        sync_contract(missing, output_dir)

    _assert_outputs_untouched(output_dir)


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        (b"", "not an OpenAPI document"),
        (b"just text\n", "not an OpenAPI document"),
        (b"openapi: 3.1.0\ninfo: {}\n", "not an OpenAPI document"),
        (b"paths: {}\n", "not an OpenAPI document"),
        (b"openapi: 3.1.0\npaths: [unclosed\n", "not readable as YAML"),
        (b"\xff\xfe", "not readable as YAML"),
    ],
)
def test_source_that_is_not_an_openapi_document_leaves_the_outputs_untouched(
    contracts_dir: Path,
    output_dir: Path,
    content: bytes,
    reason: str,
) -> None:
    (contracts_dir / "openapi.yaml").write_bytes(content)

    with pytest.raises(ContractSyncError, match=reason):
        sync_contract(contracts_dir, output_dir)

    _assert_outputs_untouched(output_dir)


@pytest.mark.parametrize(
    "errors_source",
    [
        "# Error code registry\n\nNo table here.\n",
        ERRORS_SOURCE.replace("2 codes.", "5 codes."),
        ERRORS_SOURCE.replace("404", "200"),
    ],
)
def test_defective_error_registry_source_leaves_the_outputs_untouched(
    contracts_dir: Path,
    output_dir: Path,
    errors_source: str,
) -> None:
    (contracts_dir / "data-model" / "_errors.md").write_text(errors_source, encoding="utf-8")

    with pytest.raises(ContractSyncError, match="cannot build the error registry"):
        sync_contract(contracts_dir, output_dir)

    _assert_outputs_untouched(output_dir)


def test_missing_source_file_leaves_the_outputs_untouched(
    contracts_dir: Path,
    output_dir: Path,
) -> None:
    (contracts_dir / "data-model" / "_errors.md").unlink()

    with pytest.raises(ContractSyncError, match="cannot read"):
        sync_contract(contracts_dir, output_dir)

    _assert_outputs_untouched(output_dir)


def test_failed_write_replaces_nothing_and_removes_the_staged_files(
    contracts_dir: Path,
    output_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(source: Path, target: Path) -> None:
        raise PermissionError("synthetic refusal")

    monkeypatch.setattr(sync_tool.os, "replace", refuse)

    with pytest.raises(ContractSyncError, match="cannot write the contract copy"):
        sync_contract(contracts_dir, output_dir)

    _assert_outputs_untouched(output_dir)


def test_failed_staging_of_the_second_file_replaces_nothing(
    contracts_dir: Path,
    output_dir: Path,
) -> None:
    (output_dir / "error-registry.json.tmp").mkdir()

    try:
        with pytest.raises(ContractSyncError, match="cannot write the contract copy"):
            sync_contract(contracts_dir, output_dir)
    finally:
        os.rmdir(output_dir / "error-registry.json.tmp")

    _assert_outputs_untouched(output_dir)


def test_parse_openapi_document_returns_the_document() -> None:
    assert parse_openapi_document(CONTRACT_SOURCE)["paths"] == {
        "/v1/widgets": {"get": {"responses": {}}}
    }


def test_main_returns_0_and_reports_the_synced_folder(
    contracts_dir: Path,
    output_dir: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main([str(contracts_dir), str(output_dir)]) == 0
    assert str(output_dir) in capsys.readouterr().out
    assert (output_dir / "openapi.yaml").read_bytes() == CONTRACT_SOURCE


@pytest.mark.parametrize("contracts_argument", ["", "/synthetic/missing/contracts"])
def test_main_returns_1_when_the_contracts_folder_is_unreachable(
    contracts_argument: str,
    output_dir: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main([contracts_argument, str(output_dir)]) == 1
    assert "Contract sync failed" in capsys.readouterr().err
    _assert_outputs_untouched(output_dir)


def test_main_returns_1_on_an_invalid_contract(
    contracts_dir: Path,
    output_dir: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (contracts_dir / "openapi.yaml").write_bytes(b"- synthetic\n")

    assert main([str(contracts_dir), str(output_dir)]) == 1
    assert "not an OpenAPI document" in capsys.readouterr().err


def test_main_returns_2_on_wrong_usage(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 2
    assert main(["a", "b", "c"]) == 2
    assert "Usage:" in capsys.readouterr().err
