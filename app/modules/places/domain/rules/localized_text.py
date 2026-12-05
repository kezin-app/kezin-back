"""Localized `{ru, kk, en}` fields fall back to `ru` when the requested language is empty
(Decision Q-PLACES-1); no machine translation."""

from collections.abc import Mapping

FALLBACK_LANGUAGE = "ru"


def localized_text(value: Mapping[str, str] | None, language: str) -> str | None:
    if not value:
        return None
    return value.get(language) or value.get(FALLBACK_LANGUAGE) or None


def localized_name(name_ru: str, name_kk: str, name_en: str, language: str) -> str:
    names = {"ru": name_ru, "kk": name_kk, "en": name_en}
    return names.get(language) or name_ru


def clean_text(value: Mapping[str, str | None] | None) -> dict[str, str] | None:
    """The `{ru, kk, en}` map without blank languages and with trimmed values; null when no
    language is left. No machine translation: a missing language stays missing."""
    if not value:
        return None
    cleaned = {
        language: text.strip()
        for language, text in value.items()
        if text is not None and text.strip()
    }
    return cleaned or None
