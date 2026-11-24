"""Generate docs/api/error-registry.json from the contract's error registry table.

Usage: python tool/contracts/error_registry.py <path to _errors.md> [output json]
"""

import json
import re
import sys
from pathlib import Path

DEFAULT_OUTPUT = Path(__file__).resolve().parents[2] / "docs" / "api" / "error-registry.json"

_TABLE_HEADER = ("code", "HTTP", "owner")
_CODE_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]*$")
_OWNER_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")
_DECLARED_COUNT_PATTERN = re.compile(r"^(\d+) codes\.$", re.MULTILINE)


class ErrorRegistrySourceError(ValueError):
    pass


def _cells(line: str) -> list[str]:
    return [cell.strip().strip("`") for cell in line.strip().strip("|").split("|")]


def _is_separator(cells: list[str]) -> bool:
    return all(cell and set(cell) <= {"-", ":"} for cell in cells)


def _registry_rows(markdown: str) -> list[list[str]]:
    rows: list[list[str]] = []
    in_registry_table = False
    for line in markdown.splitlines():
        if not line.lstrip().startswith("|"):
            if in_registry_table:
                break
            continue
        cells = _cells(line)
        if not in_registry_table:
            in_registry_table = tuple(cells[: len(_TABLE_HEADER)]) == _TABLE_HEADER
            continue
        if _is_separator(cells):
            continue
        rows.append(cells)
    if not in_registry_table:
        raise ErrorRegistrySourceError("table 'code | HTTP | owner' was not found")
    return rows


def parse_error_registry(markdown: str) -> dict[str, dict[str, int | str]]:
    registry: dict[str, dict[str, int | str]] = {}
    for cells in _registry_rows(markdown):
        if len(cells) < len(_TABLE_HEADER):
            raise ErrorRegistrySourceError(f"row has too few columns: {cells}")
        code, raw_status, owner = cells[: len(_TABLE_HEADER)]
        if not _CODE_PATTERN.fullmatch(code):
            raise ErrorRegistrySourceError(f"invalid error code: {code!r}")
        if code in registry:
            raise ErrorRegistrySourceError(f"duplicate error code: {code}")
        if not raw_status.isdecimal() or not 400 <= int(raw_status) <= 599:
            raise ErrorRegistrySourceError(f"invalid HTTP status for {code}: {raw_status!r}")
        if not _OWNER_PATTERN.fullmatch(owner):
            raise ErrorRegistrySourceError(f"invalid owner for {code}: {owner!r}")
        registry[code] = {"status": int(raw_status), "owner": owner}

    if not registry:
        raise ErrorRegistrySourceError("the registry table has no rows")
    declared_count = _DECLARED_COUNT_PATTERN.search(markdown)
    if declared_count is None:
        raise ErrorRegistrySourceError("the line '<N> codes.' declaring the row count is missing")
    if int(declared_count.group(1)) != len(registry):
        raise ErrorRegistrySourceError(
            f"the document declares {declared_count.group(1)} codes, the table has {len(registry)}"
        )
    return dict(sorted(registry.items()))


def render_error_registry(registry: dict[str, dict[str, int | str]]) -> str:
    return json.dumps(registry, indent=2, ensure_ascii=True) + "\n"


def main(arguments: list[str]) -> int:
    if not 1 <= len(arguments) <= 2:
        print(__doc__, file=sys.stderr)
        return 2
    source = Path(arguments[0])
    output = Path(arguments[1]) if len(arguments) == 2 else DEFAULT_OUTPUT
    try:
        registry = parse_error_registry(source.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ErrorRegistrySourceError) as exc:
        print(f"Cannot build the error registry from {source}: {exc}", file=sys.stderr)
        return 1
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(render_error_registry(registry), encoding="utf-8")
    except OSError as exc:
        print(f"Cannot write the error registry to {output}: {exc}", file=sys.stderr)
        return 1
    print(f"Wrote {len(registry)} error codes to {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
