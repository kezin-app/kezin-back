"""Document version numbers: `major.minor`, compared numerically (legal_documents.md §2.1)."""

import re
from typing import Final

_VERSION: Final = re.compile(r"^(\d+)\.(\d+)$", re.ASCII)

VersionKey = tuple[int, int]


def parse_version(value: str) -> VersionKey:
    """Raises `ValueError` when `value` is not `major.minor`."""
    match = _VERSION.fullmatch(value)
    if match is None:
        raise ValueError(f"not a document version: {value!r}")
    major, minor = match.groups()
    return int(major), int(minor)


def latest_version(versions: list[str]) -> str | None:
    """The highest version by `(major, minor)`: `1.10` is after `1.9`."""
    return max(versions, key=parse_version, default=None)
