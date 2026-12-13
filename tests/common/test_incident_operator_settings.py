import pytest

from app.core.config import (
    INCIDENT_OPERATOR_CONTACT_PLACEHOLDER,
    INCIDENT_OPERATOR_NAME_PLACEHOLDER,
    IntegrationSettingsError,
    check_incident_operator,
)


@pytest.mark.parametrize("environment", ["development", "test"])
def test_the_placeholders_are_allowed_in_development_and_test(environment: str) -> None:
    check_incident_operator(
        name=INCIDENT_OPERATOR_NAME_PLACEHOLDER,
        contact=INCIDENT_OPERATOR_CONTACT_PLACEHOLDER,
        environment=environment,
    )


@pytest.mark.parametrize(
    ("name", "contact", "setting"),
    [
        (INCIDENT_OPERATOR_NAME_PLACEHOLDER, "legal@example.test", "INCIDENT_OPERATOR_NAME"),
        (" ", "legal@example.test", "INCIDENT_OPERATOR_NAME"),
        ("Real Name", INCIDENT_OPERATOR_CONTACT_PLACEHOLDER, "INCIDENT_OPERATOR_CONTACT"),
        ("Real Name", "", "INCIDENT_OPERATOR_CONTACT"),
    ],
)
@pytest.mark.parametrize("environment", ["production", "staging"])
def test_an_empty_value_or_placeholder_is_refused_elsewhere(
    name: str, contact: str, setting: str, environment: str
) -> None:
    with pytest.raises(IntegrationSettingsError, match=setting):
        check_incident_operator(name=name, contact=contact, environment=environment)


def test_real_values_pass_in_production() -> None:
    check_incident_operator(
        name="Real Name", contact="legal@example.test", environment="production"
    )
