"""Event languages (data model "Languages"): no table, the common `SpokenLanguage` values.

Position order is kk, ru, en, other (Decision D-12). A name is the localization key
`language_<code>` (D-E4-5).
"""

LANGUAGE_CODES: tuple[str, ...] = ("kk", "ru", "en", "other")


def language_name_key(code: str) -> str:
    return f"language_{code}"
