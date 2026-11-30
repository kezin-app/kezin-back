import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from app.common.events.json_safe import to_json_safe

PHONE_PATTERN = re.compile(r"\+[1-9]\d{6,14}(?!\d)")
_VISIBLE_TAIL_DIGITS = 4


@dataclass(frozen=True)
class PreparedDetails:
    details: dict[str, Any]
    masked_phone_count: int


def prepare_details(details: Mapping[str, Any]) -> PreparedDetails:
    """Plain JSON data with every E.164 phone number masked (`+7******4567`).

    Ids and times are converted as in event payloads. Floats are refused: the stored form must
    read back unchanged so that the hash can be recomputed; keep a decimal as text.
    """
    converted = to_json_safe(details, "audit details")
    _refuse_floats(converted, "audit details")
    counter = _Counter()
    return PreparedDetails(_mask(converted, counter), counter.value)


def mask_phone_numbers(text: str) -> str:
    return PHONE_PATTERN.sub(lambda match: _mask_number(match.group()), text)


class _Counter:
    def __init__(self) -> None:
        self.value = 0


def _mask(value: Any, counter: _Counter) -> Any:
    if isinstance(value, str):
        masked = mask_phone_numbers(value)
        if masked != value:
            counter.value += len(PHONE_PATTERN.findall(value))
        return masked
    if isinstance(value, dict):
        return {key: _mask(item, counter) for key, item in value.items()}
    if isinstance(value, list):
        return [_mask(item, counter) for item in value]
    return value


def _mask_number(number: str) -> str:
    digits = number[1:]
    hidden = len(digits) - 1 - _VISIBLE_TAIL_DIGITS
    return f"+{digits[0]}{'*' * hidden}{digits[-_VISIBLE_TAIL_DIGITS:]}"


def _refuse_floats(value: Any, path: str) -> None:
    if isinstance(value, float):
        raise ValueError(f"{path} holds a float; store a decimal as text")
    if isinstance(value, dict):
        for key, item in value.items():
            _refuse_floats(item, f"{path}.{key}")
    if isinstance(value, list):
        for index, item in enumerate(value):
            _refuse_floats(item, f"{path}[{index}]")
