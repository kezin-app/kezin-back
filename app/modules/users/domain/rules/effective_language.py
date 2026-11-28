"""The effective language of an account (Decision D-11; BRQ-14 S1.1–S1.3, AC1–AC3).

With `interface_language = system` the effective language is the request's resolved language
(`ru`, `kk` or `en`; anything else is `ru`). A manual choice is the effective language itself.
"""

from app.modules.users.domain.enums import InterfaceLanguage, Language

FALLBACK_LANGUAGE = Language.RU


def effective_language_for(
    interface_language: InterfaceLanguage, request_language: str
) -> Language:
    if interface_language is not InterfaceLanguage.SYSTEM:
        return Language(interface_language.value)
    try:
        return Language(request_language)
    except ValueError:
        return FALLBACK_LANGUAGE
