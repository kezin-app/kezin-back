"""`AppConfigReader` over `app_parameters` (`_ports.md`; BRQ-04 S1.5, A14).

An unknown key or a value of the other type raises; there is never a silent default.
"""

from app.common.contracts.app_config import AppConfigValueTypeError, UnknownAppConfigKeyError
from app.modules.app_configs.domain.interfaces.repositories import AppParameterRepository


class AppConfigsAppConfigReader:
    def __init__(self, parameters: AppParameterRepository) -> None:
        self._parameters = parameters

    async def get_bool(self, key: str) -> bool:
        value = await self._read(key, "bool")
        return bool(value)

    async def get_int(self, key: str) -> int:
        value = await self._read(key, "int")
        return int(value)

    async def _read(self, key: str, expected_type: str) -> bool | int:
        stored = await self._parameters.get_value(key)
        if stored is None:
            raise UnknownAppConfigKeyError(key)
        value_type, value = stored
        if value_type != expected_type:
            raise AppConfigValueTypeError(f"{key} is {value_type}, not {expected_type}")
        return value
