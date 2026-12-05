import asyncio
import logging
from collections.abc import Sequence
from uuid import UUID, uuid4

import pytest

from app.modules.incidents.infrastructure.integrations.logging_incident_notice_sender import (
    ACTIVE_USERS_PAGE_SIZE,
    LoggingIncidentNoticeSender,
)

TEXTS = {"ru": "Private text ru", "kk": "Private text kk", "en": "Private text en"}


class _ActiveUsers:
    def __init__(self, count: int) -> None:
        self._ids = [uuid4() for _ in range(count)]
        self.pages: list[tuple[int, int]] = []

    async def list_active_user_ids(self, offset: int, limit: int) -> Sequence[UUID]:
        self.pages.append((offset, limit))
        return self._ids[offset : offset + limit]


def _sender(accounts: _ActiveUsers) -> LoggingIncidentNoticeSender:
    return LoggingIncidentNoticeSender(
        accounts_for=lambda _session: accounts  # type: ignore[arg-type, return-value]
    )


def _send(
    sender: LoggingIncidentNoticeSender,
    audience: str,
    user_ids: Sequence[UUID],
    incident_id: UUID | None = None,
) -> int:
    return asyncio.run(
        sender.send(
            None,  # type: ignore[arg-type]
            incident_id or uuid4(),
            audience,  # type: ignore[arg-type]
            user_ids,
            {"push", "in_app"},
            TEXTS,
        )
    )


def test_listed_users_return_their_count_without_reading_accounts() -> None:
    accounts = _ActiveUsers(5)

    assert _send(_sender(accounts), "listed_users", [uuid4(), uuid4(), uuid4()]) == 3
    assert accounts.pages == []


def test_an_empty_listed_audience_returns_zero() -> None:
    assert _send(_sender(_ActiveUsers(5)), "listed_users", []) == 0


@pytest.mark.parametrize(
    ("active", "pages"),
    [
        (0, 1),
        (3, 1),
        (ACTIVE_USERS_PAGE_SIZE, 2),
        (ACTIVE_USERS_PAGE_SIZE * 2 + 1, 3),
    ],
)
def test_all_active_users_count_every_page(active: int, pages: int) -> None:
    accounts = _ActiveUsers(active)

    assert _send(_sender(accounts), "all_active_users", []) == active
    assert accounts.pages == [
        (index * ACTIVE_USERS_PAGE_SIZE, ACTIVE_USERS_PAGE_SIZE) for index in range(pages)
    ]


def test_the_notice_is_logged_as_not_delivered_without_texts_or_user_ids(
    caplog: pytest.LogCaptureFixture,
) -> None:
    incident_id = uuid4()
    user_id = uuid4()

    with caplog.at_level(logging.WARNING):
        _send(_sender(_ActiveUsers(0)), "listed_users", [user_id], incident_id)

    assert [record.levelno for record in caplog.records] == [logging.WARNING]
    assert "interim_incident_notice_not_delivered" in caplog.text
    assert "nothing is delivered" in caplog.text
    assert f"incident_id={incident_id}" in caplog.text
    assert "audience=listed_users" in caplog.text
    assert "channels=in_app,push" in caplog.text
    assert "recipients=1" in caplog.text
    assert str(user_id) not in caplog.text
    assert "Private text" not in caplog.text


def test_the_core_binding_is_the_interim_adapter() -> None:
    from app.core.dependencies import get_incident_notice_service

    service = get_incident_notice_service()

    assert isinstance(service, LoggingIncidentNoticeSender)
