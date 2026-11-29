"""`SqlAlchemyDataExportRepository` and the history reads of the export over PostgreSQL (users
story 3-9; users.md §2.8). No S3 store is needed. Every test works in one session and rolls it
back."""

from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.users.domain.entities import (
    DataExport,
    DataExportFile,
    DocumentVersion,
    NewAcknowledgment,
    NewConsentRecord,
    NewDataExport,
)
from app.modules.users.domain.enums import (
    AcknowledgmentType,
    ConsentMethod,
    ConsentType,
    DataExportSource,
    DataExportStatus,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_consent_repository import (
    SqlAlchemyConsentRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_data_export_repository import (
    SqlAlchemyDataExportRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import UserModel
from tests.integration_helpers import app_profile_fields, run_db_operation

pytestmark = pytest.mark.integration

NOW = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)
TERMS = DocumentVersion(document_type="terms_of_service", version="1.0")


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


async def _export(
    repository: SqlAlchemyDataExportRepository, user_id: UUID, *, requested_at: datetime = NOW
) -> DataExport:
    return await repository.insert(
        user_id,
        NewDataExport(
            source=DataExportSource.USER, requested_at=requested_at, due_on=date(2026, 12, 18)
        ),
    )


async def _ready(
    repository: SqlAlchemyDataExportRepository, user_id: UUID, link_expires_at: datetime
) -> DataExport:
    export = await _export(repository, user_id)
    await repository.mark_ready(
        export.id,
        DataExportFile(
            object_key=f"exports/{user_id}/{export.id}.json",
            size_bytes=10,
            ready_at=link_expires_at - timedelta(days=7),
            link_expires_at=link_expires_at,
        ),
    )
    loaded = await repository.get(export.id)
    assert loaded is not None
    return loaded


def test_lock_returns_the_export_or_none() -> None:
    async def test(session: AsyncSession) -> None:
        repository = SqlAlchemyDataExportRepository(session)
        export = await _export(repository, await _user(session))

        assert await repository.lock(export.id) == export
        assert await repository.lock(uuid4()) is None

    _rolled_back(test)


def test_bump_attempts_returns_and_stores_the_new_count() -> None:
    async def test(session: AsyncSession) -> None:
        repository = SqlAlchemyDataExportRepository(session)
        export = await _export(repository, await _user(session))

        assert [await repository.bump_attempts(export.id) for _ in range(3)] == [1, 2, 3]
        stored = await repository.get(export.id)
        assert stored is not None and stored.attempts == 3

    _rolled_back(test)


def test_mark_ready_records_the_file_and_the_link() -> None:
    async def test(session: AsyncSession) -> None:
        repository = SqlAlchemyDataExportRepository(session)
        user_id = await _user(session)
        export = await _export(repository, user_id)
        link = NOW + timedelta(days=7)

        await repository.mark_ready(
            export.id,
            DataExportFile(
                object_key="exports/a/b.json", size_bytes=321, ready_at=NOW, link_expires_at=link
            ),
        )

        stored = await repository.get(export.id)
        assert stored is not None
        assert (
            stored.status,
            stored.object_key,
            stored.size_bytes,
            stored.ready_at,
            stored.link_expires_at,
        ) == (DataExportStatus.READY, "exports/a/b.json", 321, NOW, link)

    _rolled_back(test)


def test_lock_link_expired_takes_ready_exports_whose_link_is_not_after_now() -> None:
    async def test(session: AsyncSession) -> None:
        repository = SqlAlchemyDataExportRepository(session)
        user_id = await _user(session)
        past = await _ready(repository, user_id, NOW - timedelta(seconds=1))
        at_the_limit = await _ready(repository, user_id, NOW)
        await _ready(repository, user_id, NOW + timedelta(seconds=1))
        await _export(repository, user_id)  # preparing
        gone = await _ready(repository, user_id, NOW - timedelta(days=1))
        await repository.mark_expired(gone.id)

        found = await repository.lock_link_expired(NOW, limit=100)

        assert [export.id for export in found if export.user_id == user_id] == [
            past.id,
            at_the_limit.id,
        ]

    _rolled_back(test)


def test_lock_link_expired_orders_oldest_link_first_and_honours_limit_and_after() -> None:
    async def test(session: AsyncSession) -> None:
        repository = SqlAlchemyDataExportRepository(session)
        user_id = await _user(session)
        # Far in the past, so no other row of the shared test database sorts before these.
        base = datetime(2001, 1, 1, tzinfo=UTC)
        newest = await _ready(repository, user_id, base + timedelta(hours=3))
        oldest = await _ready(repository, user_id, base + timedelta(hours=1))
        middle = await _ready(repository, user_id, base + timedelta(hours=2))

        everything = await repository.lock_link_expired(NOW, limit=10_000)
        limited = await repository.lock_link_expired(NOW, limit=2)
        rest = await repository.lock_link_expired(NOW, limit=10_000, after=everything[1])

        mine = {oldest.id, middle.id, newest.id}
        assert [export.id for export in everything if export.id in mine] == [
            oldest.id,
            middle.id,
            newest.id,
        ]
        assert limited == everything[:2]
        assert rest == everything[2:]

    _rolled_back(test)


def test_mark_expired_clears_the_file_and_keeps_the_history() -> None:
    async def test(session: AsyncSession) -> None:
        repository = SqlAlchemyDataExportRepository(session)
        ready = await _ready(repository, await _user(session), NOW)

        await repository.mark_expired(ready.id)

        stored = await repository.get(ready.id)
        assert stored is not None
        assert (stored.status, stored.object_key) == (DataExportStatus.EXPIRED, None)
        assert (stored.ready_at, stored.link_expires_at, stored.size_bytes) == (
            ready.ready_at,
            ready.link_expires_at,
            ready.size_bytes,
        )

    _rolled_back(test)


def test_get_exported_account_shows_the_owners_row() -> None:
    async def test(session: AsyncSession) -> None:
        repository = SqlAlchemyDataExportRepository(session)
        user_id = await _user(session)

        account = await repository.get_exported_account(user_id)

        assert account is not None
        assert (account.user_id, account.display_name, account.is_deleted) == (
            user_id,
            "Seed User",
            False,
        )
        assert await repository.get_exported_account(uuid4()) is None

    _rolled_back(test)


@pytest.mark.parametrize("how", ["status", "deleted_at"])
def test_get_exported_account_marks_an_erased_account(how: str) -> None:
    async def test(session: AsyncSession) -> None:
        repository = SqlAlchemyDataExportRepository(session)
        user_id = await _user(session)
        values: dict[str, object] = (
            {"status": "deleted", "deleted_at": NOW, "display_name": None}
            if how == "status"
            else {"deleted_at": NOW}
        )
        await session.execute(update(UserModel).where(UserModel.id == user_id).values(**values))

        account = await repository.get_exported_account(user_id)

        assert account is not None and account.is_deleted is True

    _rolled_back(test)


def test_the_consent_history_and_acknowledgments_are_listed_oldest_first() -> None:
    async def test(session: AsyncSession) -> None:
        consents = SqlAlchemyConsentRepository(session)
        user_id = await _user(session)
        other_id = await _user(session)
        # Inserted out of order; two records share a time and fall back to the id.
        for offset, consent_type, granted in (
            (3, ConsentType.C5, False),
            (1, ConsentType.C1, True),
            (2, ConsentType.C5, True),
        ):
            await consents.insert_consent_record(
                user_id,
                NewConsentRecord(
                    consent_type=consent_type,
                    granted=granted,
                    documents=(TERMS,) if granted else (),
                    method=ConsentMethod.SETTINGS,
                ),
                NOW + timedelta(days=offset),
            )
        await consents.insert_consent_record(
            other_id,
            NewConsentRecord(
                consent_type=ConsentType.C1,
                granted=True,
                documents=(TERMS,),
                method=ConsentMethod.REGISTRATION,
            ),
            NOW,
        )
        tie_a = await consents.insert_consent_record(
            user_id,
            NewConsentRecord(
                consent_type=ConsentType.C2,
                granted=True,
                documents=(TERMS,),
                method=ConsentMethod.REGISTRATION,
            ),
            NOW + timedelta(days=9),
        )
        tie_b = await consents.insert_consent_record(
            user_id,
            NewConsentRecord(
                consent_type=ConsentType.C2,
                granted=False,
                documents=(),
                method=ConsentMethod.SETTINGS,
            ),
            NOW + timedelta(days=9),
        )
        for offset, key in ((2, "b"), (1, "a")):
            await consents.insert_or_get_acknowledgment(
                user_id,
                NewAcknowledgment(
                    type=AcknowledgmentType.PARTICIPANT, documents=(TERMS,), documents_key=key
                ),
                NOW + timedelta(days=offset),
            )
        await consents.insert_or_get_acknowledgment(
            other_id,
            NewAcknowledgment(
                type=AcknowledgmentType.ORGANIZER, documents=(TERMS,), documents_key="x"
            ),
            NOW,
        )

        records = await consents.list_consent_records(user_id)
        acknowledgments = await consents.list_acknowledgments(user_id)

        assert {record.user_id for record in records} == {user_id}
        assert [record.recorded_at for record in records] == sorted(
            record.recorded_at for record in records
        )
        assert [record.consent_type for record in records[:3]] == [
            ConsentType.C1,
            ConsentType.C5,
            ConsentType.C5,
        ]
        assert [record.id for record in records[-2:]] == sorted([tie_a.id, tie_b.id])
        assert [ack.accepted_at for ack in acknowledgments] == [
            NOW + timedelta(days=1),
            NOW + timedelta(days=2),
        ]

    _rolled_back(test)


def test_lock_open_for_user_returns_only_that_users_preparing_and_ready_exports() -> None:
    async def test(session: AsyncSession) -> None:
        repository = SqlAlchemyDataExportRepository(session)
        user_id, other_id = await _user(session), await _user(session)
        first = await _export(repository, user_id, requested_at=NOW)
        ready = await _ready(repository, user_id, NOW + timedelta(days=7))
        expired = await _ready(repository, user_id, NOW)
        await repository.mark_expired(expired.id)
        await _ready(repository, other_id, NOW + timedelta(days=7))

        locked = await repository.lock_open_for_user(user_id)

        assert [export.id for export in locked] == sorted(
            [first.id, ready.id], key=lambda export_id: (NOW, export_id)
        )
        assert {export.status for export in locked} == {
            DataExportStatus.PREPARING,
            DataExportStatus.READY,
        }
        assert await repository.lock_open_for_user(uuid4()) == []

    _rolled_back(test)
