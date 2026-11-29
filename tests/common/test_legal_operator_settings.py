import pytest

from app.core.config import (
    LEGAL_OPERATOR_EMAIL_PLACEHOLDER,
    LEGAL_OPERATOR_NAME_PLACEHOLDER,
    IntegrationSettingsError,
    check_legal_operator,
)


@pytest.mark.parametrize("environment", ["development", "test"])
def test_the_placeholders_are_allowed_in_development_and_test(environment: str) -> None:
    check_legal_operator(
        name=LEGAL_OPERATOR_NAME_PLACEHOLDER,
        contact_email=LEGAL_OPERATOR_EMAIL_PLACEHOLDER,
        environment=environment,
    )


@pytest.mark.parametrize(
    ("name", "email"),
    [
        (LEGAL_OPERATOR_NAME_PLACEHOLDER, "legal@example.test"),
        ("Real Name", LEGAL_OPERATOR_EMAIL_PLACEHOLDER),
        (" ", "legal@example.test"),
    ],
)
def test_a_placeholder_is_refused_outside_development_and_test(name: str, email: str) -> None:
    with pytest.raises(IntegrationSettingsError):
        check_legal_operator(name=name, contact_email=email, environment="production")


def test_real_values_pass_in_production() -> None:
    check_legal_operator(
        name="Real Name", contact_email="legal@example.test", environment="production"
    )
