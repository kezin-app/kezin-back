import asyncio
from uuid import uuid4

from app.common.contracts.reliability import OwnReliability
from app.modules.users.infrastructure.integrations.empty_reliability_reader import (
    EmptyReliabilityReader,
)

READER = EmptyReliabilityReader()


def test_own_reliability_has_no_percent_and_no_restriction() -> None:
    assert asyncio.run(READER.get_own_reliability(uuid4())) == OwnReliability(
        reliability_percent=None, counted_confirmations=0, attended=0, restriction=None
    )


def test_no_restriction_exists() -> None:
    assert asyncio.run(READER.get_restriction(uuid4())) is None
