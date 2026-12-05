import pytest

from app.modules.app_configs.domain.exceptions import VersionOrderInvalidError
from app.modules.app_configs.domain.rules.version_order import check_version_order


@pytest.mark.parametrize(
    ("latest", "minimum"),
    [("1.2.0", "1.1.0"), ("1.2.0", "1.2.0"), ("1.10.0", "1.9.0"), ("2.0.0", "1.99.99")],
)
def test_a_minimum_at_or_below_the_latest_is_accepted(latest: str, minimum: str) -> None:
    check_version_order(latest, minimum)


@pytest.mark.parametrize(
    ("latest", "minimum"), [("1.9.0", "1.10.0"), ("1.2.0", "1.2.1"), ("1.99.99", "2.0.0")]
)
def test_a_minimum_above_the_latest_is_refused_by_numeric_compare(
    latest: str, minimum: str
) -> None:
    with pytest.raises(VersionOrderInvalidError) as raised:
        check_version_order(latest, minimum)

    assert raised.value.code == "APP_CONFIG_VERSION_ORDER_INVALID"
    assert raised.value.details["field_errors"][0]["field_name"] == "minimum_version"


def test_a_value_that_is_not_semver_is_a_value_error() -> None:
    with pytest.raises(ValueError):
        check_version_order("1.0", "1.0.0")
