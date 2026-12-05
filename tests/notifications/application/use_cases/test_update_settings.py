import asyncio
from collections.abc import Mapping
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from app.modules.notifications.application.use_cases.get_settings import GetSettingsUseCase
from app.modules.notifications.application.use_cases.update_settings import UpdateSettingsUseCase
from app.modules.notifications.domain.entities import SettingChange, SettingSwitch
from app.modules.notifications.domain.enums import NotificationType as T
from app.modules.notifications.domain.exceptions import NotificationTypeLockedError

NOW = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)
USER = uuid4()


class _Settings:
    def __init__(self) -> None:
        self.rows: dict[tuple[UUID, T], SettingSwitch] = {}

    async def list_switches(self, user_id: UUID) -> list[SettingSwitch]:
        return [row for (owner, _), row in self.rows.items() if owner == user_id]

    async def save_switches(
        self, user_id: UUID, switches: Mapping[T, bool], *, updated_at: datetime
    ) -> None:
        for notification_type, enabled in switches.items():
            self.rows[(user_id, notification_type)] = SettingSwitch(
                notification_type, enabled, updated_at
            )


class _UnitOfWork:
    def __init__(self) -> None:
        self.commits = 0

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        raise AssertionError("not used")


def test_defaults_have_no_updated_at() -> None:
    result = asyncio.run(GetSettingsUseCase(_Settings()).execute(USER))

    assert len(result.items) == 15
    assert all(row.enabled for row in result.items)
    assert result.updated_at is None


def test_an_optional_switch_is_stored_committed_and_returned() -> None:
    settings, unit_of_work = _Settings(), _UnitOfWork()

    result = asyncio.run(
        UpdateSettingsUseCase(settings, unit_of_work, clock=lambda: NOW).execute(
            USER, [SettingChange(T.CHAT_MESSAGE, False)]
        )
    )

    assert unit_of_work.commits == 1
    assert {row.type: row.enabled for row in result.items}[T.CHAT_MESSAGE] is False
    assert result.updated_at == NOW


def test_a_locked_change_stores_nothing() -> None:
    settings, unit_of_work = _Settings(), _UnitOfWork()

    with pytest.raises(NotificationTypeLockedError):
        asyncio.run(
            UpdateSettingsUseCase(settings, unit_of_work, clock=lambda: NOW).execute(
                USER,
                [SettingChange(T.CHAT_MESSAGE, False), SettingChange(T.DATA_EXPORT, False)],
            )
        )

    assert settings.rows == {}
    assert unit_of_work.commits == 0


def test_only_locked_types_turned_on_commits_nothing() -> None:
    settings, unit_of_work = _Settings(), _UnitOfWork()

    result = asyncio.run(
        UpdateSettingsUseCase(settings, unit_of_work, clock=lambda: NOW).execute(
            USER, [SettingChange(T.ACCOUNT_SECURITY, True)]
        )
    )

    assert unit_of_work.commits == 0
    assert result.updated_at is None
