import pytest

from app.modules.users.domain.enums import InterfaceLanguage, Language
from app.modules.users.domain.rules.effective_language import effective_language_for


@pytest.mark.parametrize(
    ("request_language", "expected"),
    [("kk", Language.KK), ("en", Language.EN), ("ru", Language.RU)],
)
def test_system_follows_the_request_language(request_language: str, expected: Language) -> None:
    assert effective_language_for(InterfaceLanguage.SYSTEM, request_language) is expected


@pytest.mark.parametrize("request_language", ["de", "", "kk-KZ"])
def test_system_falls_back_to_russian(request_language: str) -> None:
    assert effective_language_for(InterfaceLanguage.SYSTEM, request_language) is Language.RU


@pytest.mark.parametrize(
    ("interface_language", "expected"),
    [
        (InterfaceLanguage.EN, Language.EN),
        (InterfaceLanguage.KK, Language.KK),
        (InterfaceLanguage.RU, Language.RU),
    ],
)
def test_a_manual_choice_ignores_the_request_language(
    interface_language: InterfaceLanguage, expected: Language
) -> None:
    assert (
        effective_language_for(interface_language, "kk" if expected != "kk" else "en") is expected
    )
