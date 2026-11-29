"""Rules of the public document reads (BRQ-14 R4, R6; D-E6-1, D-E6-7)."""

from typing import Final

PREVAILING_LANGUAGE: Final = "kk"
FALLBACK_LANGUAGE: Final = "ru"
CURRENT_SORT_KEYS: Final = ("document_type", "effective_at")
VERSION_SORT_KEYS: Final = ("effective_at", "version")
PUBLIC_STATUSES: Final = ("announced", "effective", "superseded")


def is_authoritative(language: str) -> bool:
    """Kazakh and Russian are authoritative; English is a courtesy translation (R4)."""
    return language in ("kk", "ru")
