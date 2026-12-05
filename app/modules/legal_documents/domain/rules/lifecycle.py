"""Rules of the staff lifecycle of a version (legal_documents.md §3; BRQ-14 4.6, A3)."""

from typing import Final

from app.modules.legal_documents.domain.rules.versions import parse_version

ADMIN_SORT_KEYS: Final = ("created_at", "effective_at")


def is_increasing(candidate: str, existing: list[str]) -> bool:
    """`candidate` is greater, by `(major, minor)`, than every existing version of the type."""
    key = parse_version(candidate)
    return all(key > parse_version(version) for version in existing)
