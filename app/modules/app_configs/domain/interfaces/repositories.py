from collections.abc import Mapping
from datetime import date
from typing import Protocol


class WorkingCalendarRepository(Protocol):
    async def list_overrides(self, first: date, last: date) -> Mapping[date, bool]: ...

    async def get_override(self, day: date) -> bool | None: ...


class AppParameterRepository(Protocol):
    async def get_value(self, key: str) -> tuple[str, bool | int] | None:
        """`(value_type, value)` of the parameter, `None` for an unknown key."""
        ...
