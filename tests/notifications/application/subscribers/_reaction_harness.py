"""Builds the story 20-9 subscribers over in-memory doubles (no database)."""

from dataclasses import replace
from datetime import UTC, datetime
from typing import Any, cast
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.accounts import AccountReader
from app.common.contracts.blocks import BlockReader
from app.common.contracts.event_facts import EventReader
from app.common.events.envelope import EventEnvelope
from app.common.events.outbox import EventOutbox
from app.core.dependencies import build_event_registry, build_notification_deps
from app.modules.notifications.application.dto import NotificationDeps
from app.modules.notifications.domain.interfaces.repositories import (
    NotificationRepository,
    SettingRepository,
)
from tests.notifications.application.use_cases._reaction_doubles import (
    NOON,
    Accounts,
    Blocks,
    Events,
    Notifications,
    Outbox,
    Settings,
)

SESSION = cast(AsyncSession, object())


class Harness:
    def __init__(self, users: list[UUID], events: Events, *, blocked: Any = ()) -> None:
        self.notifications = Notifications()
        self.outbox = Outbox()
        self.deps: NotificationDeps = replace(
            build_notification_deps(build_event_registry()),
            notifications_for=lambda _s: cast(NotificationRepository, self.notifications),
            settings_for=lambda _s: cast(SettingRepository, Settings()),
            accounts_for=lambda _s: cast(AccountReader, Accounts(dict.fromkeys(users, "active"))),
            blocks_for=lambda _s: cast(BlockReader, Blocks(blocked)),
            events_for=lambda _s: cast(EventReader, events),
            outbox_for=lambda _s: cast(EventOutbox, self.outbox),
            clock=lambda: NOON,
        )


def envelope(name: str, version: int, payload: dict[str, Any]) -> EventEnvelope:
    return EventEnvelope(
        outbox_id=uuid4(),
        name=name,
        version=version,
        occurred_at=datetime(2026, 12, 7, 7, 0, tzinfo=UTC),
        aggregate_type=name.split(".")[1],
        aggregate_id=uuid4(),
        aggregate_seq=1,
        payload=payload,
    )
