"""Tunable-parameter port. Owner: app_configs. Consumers: events.

An unknown key or a value of the other type is a programming error and raises; there is never a
silent default.
"""

from typing import Protocol


class UnknownAppConfigKeyError(LookupError):
    """No `app_parameters` row has the key."""


class AppConfigValueTypeError(TypeError):
    """The parameter holds a value of the other type."""


class AppConfigReader(Protocol):
    async def get_bool(self, key: str) -> bool: ...

    async def get_int(self, key: str) -> int: ...
