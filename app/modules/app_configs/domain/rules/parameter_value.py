"""The value staff may save for a tunable parameter (BRQ-04 S1.5, A14).

A `bool` parameter takes `bool_value` and no `int_value`; an `int` parameter takes `int_value`
and no `bool_value`. Both null, both set or the other column is a mismatch. The stored
`value_type` never changes.
"""

from app.modules.app_configs.domain.exceptions import ValueTypeMismatchError


def check_value_matches_type(
    value_type: str, bool_value: bool | None, int_value: int | None
) -> None:
    """Raises `ValueTypeMismatchError` unless exactly the column of `value_type` is set. The
    error names the unexpected column when it is set, else the expected (null) column."""
    if value_type == "int":
        if bool_value is not None:
            raise ValueTypeMismatchError("bool_value")
        if int_value is None:
            raise ValueTypeMismatchError("int_value")
        return
    if int_value is not None:
        raise ValueTypeMismatchError("int_value")
    if bool_value is None or value_type != "bool":
        raise ValueTypeMismatchError("bool_value")
