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
