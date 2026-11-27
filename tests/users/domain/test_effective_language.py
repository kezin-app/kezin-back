import pytest

from app.modules.users.domain.enums import InterfaceLanguage, UserLanguage
from app.modules.users.domain.rules.effective_language import effective_language_for


@pytest.mark.parametrize(
    ("request_language", "expected"),
    [("kk", UserLanguage.KK), ("en", UserLanguage.EN), ("ru", UserLanguage.RU)],
)
def test_system_follows_the_request_language(request_language: str, expected: UserLanguage) -> None:
    assert effective_language_for(InterfaceLanguage.SYSTEM, request_language) is expected


@pytest.mark.parametrize("request_language", ["de", "", "kk-KZ"])
def test_system_falls_back_to_russian(request_language: str) -> None:
    assert effective_language_for(InterfaceLanguage.SYSTEM, request_language) is UserLanguage.RU


@pytest.mark.parametrize(
    ("interface_language", "expected"),
    [
        (InterfaceLanguage.EN, UserLanguage.EN),
        (InterfaceLanguage.KK, UserLanguage.KK),
        (InterfaceLanguage.RU, UserLanguage.RU),
    ],
)
def test_a_manual_choice_ignores_the_request_language(
    interface_language: InterfaceLanguage, expected: UserLanguage
) -> None:
    assert (
        effective_language_for(interface_language, "kk" if expected != "kk" else "en") is expected
    )
