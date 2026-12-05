"""The user notice methods of `SqlAlchemyIncidentRepository` over PostgreSQL (story 23-5): a
notice is stored whole (recipients, texts) and reads back without them, and the lifecycle update
sets `users_notified_at` once (`incidents.md` §2.1, §2.3)."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.incidents.domain.entities import (
    IncidentDraft,
    NewIncident,
    NewIncidentUserNotice,
    NoticeTexts,
)
from app.modules.incidents.domain.enums import IncidentStatus, NoticeAudience, NoticeChannel
from app.modules.incidents.infrastructure.persistence.sqlalchemy_models import (
    IncidentUserNoticeModel,
)
from app.modules.incidents.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyIncidentRepository,
)

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]
DISCOVERED = datetime(2026, 11, 25, 5, 0, tzinfo=UTC)
TEXTS = NoticeTexts(ru="Текст уведомления", kk="Хабарлама мәтіні", en="Notice text")


def _new() -> NewIncident:
    return NewIncident(
        id=uuid4(),
        incident_number=f"INC-2026-{uuid4().int % 900 + 100}",
        draft=IncidentDraft(
            title="Incident",
            description="An export file was reachable without a session.",
            discovered_at=DISCOVERED,
            responsible_person="Responsible Person",
            systems=("backend",),
            data_categories=(),
            subjects_count_estimate=None,
            consequences=None,
        ),
        registered_at=DISCOVERED + timedelta(minutes=10),
        registered_by=uuid4(),
        authority_due_at=DISCOVERED + timedelta(days=1),
    )


def test_a_notice_is_stored_whole_and_users_notified_at_is_set_once(
    integration_session_maker: SessionMaker,
) -> None:
    async def scenario() -> dict[str, Any]:
        incident = _new()
        user_ids = (uuid4(), uuid4())
        sent_at = DISCOVERED + timedelta(hours=2)
        notice = NewIncidentUserNotice(
            id=uuid4(),
            incident_id=incident.id,
            audience=NoticeAudience.LISTED_USERS,
            user_ids=user_ids,
            recipients_count=2,
            channels=(NoticeChannel.IN_APP, NoticeChannel.PUSH, NoticeChannel.SMS),
            texts=TEXTS,
            sent_at=sent_at,
            sent_by=uuid4(),
        )
        async with integration_session_maker() as session:
            repository = SqlAlchemyIncidentRepository(session)
            await repository.insert_incident(incident)
            await repository.update_lifecycle(
                incident.id,
                status=IncidentStatus.CONTAINED,
                classification=None,
                authority_notified_at=None,
            )
            await repository.insert_user_notice(notice)
            await repository.update_lifecycle(
                incident.id,
                status=IncidentStatus.USERS_NOTIFIED,
                classification=None,
                authority_notified_at=None,
                users_notified_at=sent_at,
            )
            await session.commit()
        async with integration_session_maker() as session:
            repository = SqlAlchemyIncidentRepository(session)
            stored = await session.scalar(
                select(IncidentUserNoticeModel).where(IncidentUserNoticeModel.id == notice.id)
            )
            assert stored is not None
            stored_values = (
                tuple(stored.user_ids),
                dict(stored.texts),
                list(stored.channels),
                stored.recipients_count,
            )
            read_back = await repository.list_user_notices(incident.id)
            reloaded = await repository.get_incident(incident.id)
            second_refused = False
            try:
                await repository.update_lifecycle(
                    incident.id,
                    status=IncidentStatus.USERS_NOTIFIED,
                    classification=None,
                    authority_notified_at=None,
                    users_notified_at=sent_at + timedelta(hours=1),
                )
            except DBAPIError:
                second_refused = True
            await session.rollback()
        return {
            "notice": notice,
            "stored": stored_values,
            "read_back": read_back,
            "reloaded": reloaded,
            "second_refused": second_refused,
        }

    result = asyncio.run(scenario())

    notice = result["notice"]
    assert result["stored"] == (
        notice.user_ids,
        {"ru": TEXTS.ru, "kk": TEXTS.kk, "en": TEXTS.en},
        ["in_app", "push", "sms"],
        2,
    )
    [read] = result["read_back"]
    assert (read.id, read.audience, read.channels, read.sent_at) == (
        notice.id,
        notice.audience,
        notice.channels,
        notice.sent_at,
    )
    reloaded = result["reloaded"]
    assert reloaded.status is IncidentStatus.USERS_NOTIFIED
    assert reloaded.users_notified_at == notice.sent_at
    assert result["second_refused"] is True
