import asyncio
from uuid import uuid4

from app.modules.users.infrastructure.integrations.empty_automated_decision_reader import (
    EmptyAutomatedDecisionReader,
)


def test_no_user_has_an_active_decision() -> None:
    reader = EmptyAutomatedDecisionReader()

    assert asyncio.run(reader.get_active_decision(uuid4(), "approval_only_joining", "ru")) is None
