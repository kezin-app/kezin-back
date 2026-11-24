import json
from pathlib import Path

import pytest

from tool.contracts.error_registry import (
    ErrorRegistrySourceError,
    main,
    parse_error_registry,
    render_error_registry,
)

COMMITTED_REGISTRY = Path(__file__).resolve().parents[2] / "docs" / "api" / "error-registry.json"

SOURCE = """# Error code registry

Intro text.

3 codes.

| code | HTTP | owner | also listed by | returned by operations of |
|---|---|---|---|---|
| USER_NOT_FOUND | 404 | users | — | users |
| EVENT_FULL | 409 | events | — | events |
| `FORBIDDEN` | 403 | common | — | — |

## Framework-level codes (AD-18)

| code | HTTP | emitted by |
|---|---|---|
| VALIDATION_FAILED | 422 | request validation handler |
"""


def test_registry_table_becomes_sorted_code_status_owner_entries() -> None:
    registry = parse_error_registry(SOURCE)

    assert list(registry) == ["EVENT_FULL", "FORBIDDEN", "USER_NOT_FOUND"]
    assert registry["EVENT_FULL"] == {"status": 409, "owner": "events"}
    assert registry["FORBIDDEN"] == {"status": 403, "owner": "common"}


@pytest.mark.parametrize(
    ("source", "reason"),
    [
        (
            SOURCE.replace("| EVENT_FULL | 409 | events", "| USER_NOT_FOUND | 409 | events"),
            "duplicate",
        ),
        (SOURCE.replace("| 409 |", "| 4xx |"), "invalid HTTP status"),
        (SOURCE.replace("| EVENT_FULL |", "| event_full |"), "invalid error code"),
        (SOURCE.replace("| 409 | events |", "| 409 | Events! |"), "invalid owner"),
        (SOURCE.replace("3 codes.", "4 codes."), "declares 4 codes"),
        (SOURCE.replace("3 codes.\n", ""), "row count is missing"),
        ("# No table here\n", "was not found"),
    ],
)
def test_defective_source_is_rejected(source: str, reason: str) -> None:
    with pytest.raises(ErrorRegistrySourceError, match=reason):
        parse_error_registry(source)


def test_main_writes_the_registry_file(tmp_path: Path) -> None:
    source = tmp_path / "_errors.md"
    output = tmp_path / "api" / "error-registry.json"
    source.write_text(SOURCE, encoding="utf-8")

    assert main([str(source), str(output)]) == 0
    assert json.loads(output.read_text(encoding="utf-8")) == parse_error_registry(SOURCE)
    assert main([]) == 2


def test_main_reports_unreadable_input_and_unwritable_output(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    source = tmp_path / "_errors.md"
    source.write_text(SOURCE, encoding="utf-8")
    not_utf8 = tmp_path / "binary.md"
    not_utf8.write_bytes(b"\xff\xfe\x00 3 codes.")
    blocking_file = tmp_path / "blocked"
    blocking_file.write_text("", encoding="utf-8")
    output = tmp_path / "error-registry.json"

    assert main([str(tmp_path / "missing.md"), str(output)]) == 1
    assert main([str(tmp_path), str(output)]) == 1
    assert main([str(not_utf8), str(output)]) == 1
    assert not output.exists()
    assert main([str(source), str(blocking_file / "error-registry.json")]) == 1
    assert main([str(source), str(tmp_path)]) == 1
    errors = capsys.readouterr().err.splitlines()
    assert len(errors) == 5
    assert all(line.startswith("Cannot ") for line in errors)


def test_committed_registry_is_in_the_generated_format() -> None:
    committed = COMMITTED_REGISTRY.read_text(encoding="utf-8")
    registry = json.loads(committed)

    assert committed == render_error_registry(registry)
    assert list(registry) == sorted(registry)
    assert all(set(entry) == {"status", "owner"} for entry in registry.values())
