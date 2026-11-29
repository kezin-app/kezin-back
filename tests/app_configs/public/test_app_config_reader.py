import asyncio

import pytest

from app.common.contracts.app_config import AppConfigValueTypeError, UnknownAppConfigKeyError
from app.modules.app_configs.public.app_config_reader import AppConfigsAppConfigReader


class ParametersFake:
    async def get_value(self, key: str) -> tuple[str, bool | int] | None:
        return {"a.flag": ("bool", False), "a.count": ("int", 7)}.get(key)


READER = AppConfigsAppConfigReader(ParametersFake())


def test_reads_each_type() -> None:
    assert asyncio.run(READER.get_bool("a.flag")) is False
    assert asyncio.run(READER.get_int("a.count")) == 7


def test_an_unknown_key_raises() -> None:
    with pytest.raises(UnknownAppConfigKeyError):
        asyncio.run(READER.get_bool("a.missing"))


def test_the_other_type_raises() -> None:
    with pytest.raises(AppConfigValueTypeError):
        asyncio.run(READER.get_int("a.flag"))
    with pytest.raises(AppConfigValueTypeError):
        asyncio.run(READER.get_bool("a.count"))
