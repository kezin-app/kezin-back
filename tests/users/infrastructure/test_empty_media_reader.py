import asyncio
from uuid import uuid4

from app.modules.users.infrastructure.integrations.empty_media_reader import EmptyMediaReader

READER = EmptyMediaReader()


def test_no_media_id_has_an_image() -> None:
    assert asyncio.run(READER.get_images([uuid4()])) == {}
    assert asyncio.run(READER.get_restricted_images([uuid4()])) == {}
