"""`SqlAlchemyConsentRepository` and the C5 reset over PostgreSQL (users story 3-6 review;
users.md §2.2; BRQ-10 A8). Every test works in one session and rolls it back."""

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import build_event_registry
from app.core.outbox.models import OutboxEventModel
from app.core.outbox.store import OutboxStore
from app.modules.users.application.dto import DocumentTookEffect
from app.modules.users.application.use_cases.reset_marketing_consents import (
    ResetMarketingConsentsUseCase,
)
from app.modules.users.domain.entities import DocumentVersion, NewConsentRecord
from app.modules.users.domain.enums import ConsentMethod, ConsentType
from app.modules.users.infrastructure.persistence.sqlalchemy_consent_repository import (
    SqlAlchemyConsentRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import (
    UserConsentRecordModel,
    UserModel,
)
from tests.integration_helpers import app_profile_fields, run_db_operation

pytestmark = pytest.mark.integration

NOW = datetime.now(UTC)
GRANTED_AT = NOW - timedelta(days=1)
C5_1_0 = (DocumentVersion(document_type="consent_c5_marketing", version="1.0"),)
RESET = NewConsentRecord(
    consent_type=ConsentType.C5,
    granted=False,
    documents=(DocumentVersion(document_type="consent_c5_marketing", version="1.1"),),
    method=ConsentMethod.TEXT_CHANGED,
)


def _rolled_back(test: Callable[[AsyncSession], Awaitable[None]]) -> None:
    async def run(session: AsyncSession) -> None:
        try:
            await test(session)
        finally:
            await session.rollback()

    run_db_operation(run)


async def _user(session: AsyncSession) -> UUID:
    user_id = uuid4()
    session.add(
        UserModel(
            **app_profile_fields(),
            id=user_id,
            role="user",
            status="active",
            authorization_version=1,
            created_at=NOW,
        )
    )
    await session.flush()
    return user_id


def _record(consent_type: ConsentType, granted: bool, method: ConsentMethod) -> NewConsentRecord:
    return NewConsentRecord(
        consent_type=consent_type,
        granted=granted,
        documents=C5_1_0 if granted and consent_type is ConsentType.C5 else (),
        method=method,
    )


async def _c5_rows(session: AsyncSession, user_id: UUID) -> list[tuple[bool, str]]:
    rows = await session.execute(
        select(UserConsentRecordModel.granted, UserConsentRecordModel.method)
        .where(
            UserConsentRecordModel.user_id == user_id,
            UserConsentRecordModel.consent_type == "c5",
        )
        .order_by(UserConsentRecordModel.recorded_at, UserConsentRecordModel.id)
    )
    return [(row.granted, row.method) for row in rows]


def test_the_reset_notice_is_marked_only_on_a_c5_text_changed_row() -> None:
    async def test(session: AsyncSession) -> None:
        consents = SqlAlchemyConsentRepository(session)
        user_id = await _user(session)
        withdrawn = await consents.insert_consent_record(
            user_id, _record(ConsentType.C5, False, ConsentMethod.PUSH_LINK), GRANTED_AT
        )
        c2 = await consents.insert_consent_record(
            user_id, _record(ConsentType.C2, False, ConsentMethod.SETTINGS), GRANTED_AT
        )
        reset = await consents.insert_consent_record(user_id, RESET, NOW)

        for record in (withdrawn, c2, reset):
            await consents.mark_reset_notice_seen(record.id, NOW)

        seen = dict(
            (
                await session.execute(
                    select(
                        UserConsentRecordModel.id, UserConsentRecordModel.reset_notice_seen_at
                    ).where(UserConsentRecordModel.user_id == user_id)
                )
            ).all()
        )
        assert seen == {withdrawn.id: None, c2.id: None, reset.id: NOW}

    _rolled_back(test)


def test_the_conditional_insert_writes_only_while_the_record_is_the_latest() -> None:
    async def test(session: AsyncSession) -> None:
        consents = SqlAlchemyConsentRepository(session)
        stale_user, current_user = await _user(session), await _user(session)
        granted = _record(ConsentType.C5, True, ConsentMethod.SETTINGS)
        stale = await consents.insert_consent_record(stale_user, granted, GRANTED_AT)
        current = await consents.insert_consent_record(current_user, granted, GRANTED_AT)
        # A withdrawal slipped in after the granted row was read.
        await consents.insert_consent_record(
            stale_user,
            _record(ConsentType.C5, False, ConsentMethod.PUSH_LINK),
            GRANTED_AT + timedelta(minutes=1),
        )

        skipped = await consents.insert_consent_record_if_latest(stale, RESET, NOW)
        written = await consents.insert_consent_record_if_latest(current, RESET, NOW)

        assert skipped is None
        assert await _c5_rows(session, stale_user) == [(True, "settings"), (False, "push_link")]
        assert written is not None
        assert (written.user_id, written.granted, written.method, written.documents) == (
            current_user,
            False,
            ConsentMethod.TEXT_CHANGED,
            RESET.documents,
        )
        assert await _c5_rows(session, current_user) == [
            (True, "settings"),
            (False, "text_changed"),
        ]

    _rolled_back(test)


def test_the_reset_pages_through_every_granted_user_once() -> None:
    async def test(session: AsyncSession) -> None:
        consents = SqlAlchemyConsentRepository(session)
        user_ids = [await _user(session) for _ in range(5)]
        for user_id in user_ids:
            await consents.insert_consent_record(
                user_id, _record(ConsentType.C5, True, ConsentMethod.SETTINGS), GRANTED_AT
            )

        closed = await ResetMarketingConsentsUseCase(
            consents, OutboxStore(session, build_event_registry()), clock=lambda: NOW, batch_size=2
        ).execute(
            DocumentTookEffect(
                document_type="consent_c5_marketing", version="1.1", requires_reconsent=True
            )
        )

        # The shared test database may hold other granted C5 rows; they are rolled back too.
        assert closed >= 5
        for user_id in user_ids:
            assert await _c5_rows(session, user_id) == [
                (True, "settings"),
                (False, "text_changed"),
            ]
        emitted = (
            await session.execute(
                select(OutboxEventModel.payload["user_id"].astext).where(
                    OutboxEventModel.name == "users.consent.changed",
                    OutboxEventModel.payload["user_id"].astext.in_(
                        [str(user_id) for user_id in user_ids]
                    ),
                )
            )
        ).scalars()
        assert sorted(emitted) == sorted(str(user_id) for user_id in user_ids)

    _rolled_back(test)


@pytest.mark.parametrize(
    ("status", "deleted_at"),
    [("deletion_requested", None), ("deleted", NOW), ("active", NOW)],
)
def test_marketing_reads_ignore_an_account_in_or_past_deletion(
    status: str, deleted_at: datetime | None
) -> None:
    async def test(session: AsyncSession) -> None:
        consents = SqlAlchemyConsentRepository(session)
        leaving, staying = await _user(session), await _user(session)
        await session.execute(
            update(UserModel)
            .where(UserModel.id == leaving)
            .values(status=status, deleted_at=deleted_at)
        )
        for user_id in (leaving, staying):
            await consents.insert_consent_record(
                user_id, _record(ConsentType.C5, True, ConsentMethod.SETTINGS), GRANTED_AT
            )

        assert await consents.get_marketing_consents([leaving, staying]) == {
            leaving: False,
            staying: True,
        }
        listed = {
            record.user_id
            for record in await consents.list_latest_granted_c5_records(None, 100_000)
        }
        assert staying in listed
        assert leaving not in listed

    _rolled_back(test)
