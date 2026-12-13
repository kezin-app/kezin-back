import pytest

from app.modules.auth.domain.rules.password_shapes import is_obvious_password


@pytest.mark.parametrize(
    "password",
    [
        "",
        " " * 12,
        "\t \n   \t \n   \t ",
        "a" * 12,
        "A" * 6 + "a" * 6,
        "abababababab",
        "abcabcabcabcab",
        "k7#qk7#qk7#q",
        "123456789012",
        "098765432109",
        "8901234567890",
        "qwertyuiopas",
        "ASDFGHJKLzxcv",
        "1qaz2wsx3edc",
        "abcdefghijkl",
        "lkjhgfdsapoi",
        "qwerty123456",
        "qwerty123456!",
        "aaaa1111bbbb",
        "!@#$%^&*()!@",
        "йцукенгшщзхъ",
        "фывапролджэ1234",
        "абвгдежзийкл",
    ],
)
def test_blank_repeated_and_straight_run_passwords_are_obvious(password: str) -> None:
    assert is_obvious_password(password)


@pytest.mark.parametrize(
    "password",
    [
        "correct-mountain-river-7",
        "synthetic-staff-password-1",
        "tr4-mnv8-qzk",
        "Zx9!mQ2#vL7pRt",
        "Almaty-apple-orchard",
        "moya-sobaka-lubit-sneg",
        "жёлтый-чайник-на-горе",
        "qwerty-and-a-mountain",
    ],
)
def test_other_passwords_are_not_obvious(password: str) -> None:
    assert not is_obvious_password(password)
