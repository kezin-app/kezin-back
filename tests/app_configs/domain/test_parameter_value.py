import pytest

from app.modules.app_configs.domain.exceptions import ValueTypeMismatchError
from app.modules.app_configs.domain.rules.parameter_value import check_value_matches_type


@pytest.mark.parametrize(
    ("value_type", "bool_value", "int_value"),
    [("bool", False, None), ("bool", True, None), ("int", None, 7), ("int", None, 0)],
)
def test_exactly_the_column_of_the_type_is_accepted(
    value_type: str, bool_value: bool | None, int_value: int | None
) -> None:
    check_value_matches_type(value_type, bool_value, int_value)


@pytest.mark.parametrize(
    ("value_type", "bool_value", "int_value", "field_name"),
    [
        ("bool", None, 1, "int_value"),
        ("bool", None, None, "bool_value"),
        ("bool", True, 1, "int_value"),
        ("int", True, None, "bool_value"),
        ("int", None, None, "int_value"),
        ("int", False, 3, "bool_value"),
    ],
)
def test_the_other_column_none_or_both_is_a_mismatch(
    value_type: str, bool_value: bool | None, int_value: int | None, field_name: str
) -> None:
    with pytest.raises(ValueTypeMismatchError) as raised:
        check_value_matches_type(value_type, bool_value, int_value)

    assert raised.value.code == "APP_CONFIG_VALUE_TYPE_MISMATCH"
    assert raised.value.details["field_errors"] == [
        {"field_name": field_name, "message": "app_config_value_type_mismatch"}
    ]
