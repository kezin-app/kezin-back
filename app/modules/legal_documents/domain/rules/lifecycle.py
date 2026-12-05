"""Rules of the staff lifecycle of a version (legal_documents.md §3; BRQ-14 4.6, A3)."""

from collections.abc import Collection
from datetime import datetime, timedelta
from typing import Final

from app.modules.legal_documents.domain.rules.versions import parse_version

ADMIN_SORT_KEYS: Final = ("created_at", "effective_at")
AUTHORITATIVE_LANGUAGES: Final = ("kk", "ru")
NOTICE: Final = timedelta(days=10)


def is_increasing(candidate: str, existing: list[str]) -> bool:
    """`candidate` is greater, by `(major, minor)`, than every existing version of the type."""
    key = parse_version(candidate)
    return all(key > parse_version(version) for version in existing)


def has_authoritative_texts(languages: Collection[str]) -> bool:
    """kk and ru are required before a version leaves the draft stage; en is optional
    (BRQ-14 4.3, R4; D-E6-1)."""
    return all(language in languages for language in AUTHORITATIVE_LANGUAGES)


def notice_is_long_enough(effective_at: datetime, now: datetime) -> bool:
    """At least 10 calendar days between the announcement and the effective date (BRQ-14 A3).
    Asia/Almaty has no daylight saving time, so 10 calendar days are 10 x 24 hours."""
    return effective_at >= now + NOTICE


def is_same_version(candidate: str, existing: list[str]) -> bool:
    """`candidate` equals an existing version by `(major, minor)`: `1.00` is `1.0`."""
    key = parse_version(candidate)
    return any(key == parse_version(version) for version in existing)
