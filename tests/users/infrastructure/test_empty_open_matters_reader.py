import asyncio
from uuid import uuid4

from app.modules.users.infrastructure.integrations.empty_open_matters_reader import (
    EmptyOpenMattersReader,
)


def test_no_user_has_open_matters() -> None:
    assert asyncio.run(EmptyOpenMattersReader().get_open_matters(uuid4())) == ()
