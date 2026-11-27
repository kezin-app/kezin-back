import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from app.modules.users.application.dto import DocumentTookEffect
from app.modules.users.application.use_cases.reset_marketing_consents import (
    ResetMarketingConsentsUseCase,
)
from app.modules.users.domain.entities import ConsentRecord, DocumentVersion
from app.modules.users.domain.enums import ConsentMethod, ConsentType
from app.modules.users.domain.events import CONSENT_CHANGED
from tests.users.fakes import ConsentRepositoryFake, OutboxSpy

GRANTED_AT = datetime(2026, 11, 20, tzinfo=UTC)
NOW = datetime(2026, 11, 27, 12, tzinfo=UTC)
C5_TEXT_CHANGED = DocumentTookEffect(
    document_type="consent_c5_marketing", version="1.1", requires_reconsent=True
)


def _c5(
    user_id: UUID, *, granted: bool = True, version: str = "1.0", minutes: int = 0
) -> ConsentRecord:
    return ConsentRecord(
        id=uuid4(),
        user_id=user_id,
        consent_type=ConsentType.C5,
        granted=granted,
        documents=(DocumentVersion(document_type="consent_c5_marketing", version=version),),
        method=ConsentMethod.SETTINGS,
        recorded_at=GRANTED_AT + timedelta(minutes=minutes),
    )


def _run(
    consents: ConsentRepositoryFake,
    outbox: OutboxSpy,
    change: DocumentTookEffect = C5_TEXT_CHANGED,
    batch_size: int = 500,
) -> int:
    use_case = ResetMarketingConsentsUseCase(
        consents, outbox, clock=lambda: NOW, batch_size=batch_size
    )
    return asyncio.run(use_case.execute(change))


def test_granted_c5_on_an_older_text_is_closed_with_text_changed() -> None:
    granted, withdrawn, current = uuid4(), uuid4(), uuid4()
    consents = ConsentRepositoryFake(
        _c5(granted),
        _c5(withdrawn),
        _c5(withdrawn, granted=False, minutes=1),
        _c5(current, version="1.1"),
    )
    outbox = OutboxSpy()

    closed = _run(consents, outbox)

    assert closed == 1
    latest = consents.latest(granted, ConsentType.C5)
    assert latest is not None
    assert (latest.granted, latest.method, latest.recorded_at) == (
        False,
        ConsentMethod.TEXT_CHANGED,
        NOW,
    )
    assert latest.documents == (
        DocumentVersion(document_type="consent_c5_marketing", version="1.1"),
    )
    assert len(consents.of(withdrawn)) == 2
    assert len(consents.of(current)) == 1
    assert [(event.name, event.payload["user_id"]) for event in outbox.events] == [
        (CONSENT_CHANGED, granted)
    ]


def test_a_repeated_event_closes_nothing_more() -> None:
    consents = ConsentRepositoryFake(_c5(uuid4()))
    outbox = OutboxSpy()

    assert _run(consents, outbox) == 1
    assert _run(consents, outbox) == 0
    assert len(outbox.events) == 1


def test_every_page_is_processed() -> None:
    user_ids = [uuid4() for _ in range(5)]
    consents = ConsentRepositoryFake(*(_c5(user_id) for user_id in user_ids))
    outbox = OutboxSpy()

    assert _run(consents, outbox, batch_size=2) == 5
    assert {event.payload["user_id"] for event in outbox.events} == set(user_ids)


def test_other_documents_and_changes_without_reconsent_are_ignored() -> None:
    consents = ConsentRepositoryFake(_c5(uuid4()))
    outbox = OutboxSpy()

    assert (
        _run(
            consents,
            outbox,
            DocumentTookEffect(
                document_type="consent_c5_marketing", version="1.1", requires_reconsent=False
            ),
        )
        == 0
    )
    assert (
        _run(
            consents,
            outbox,
            DocumentTookEffect(
                document_type="privacy_policy", version="1.1", requires_reconsent=True
            ),
        )
        == 0
    )
    assert outbox.events == []


def test_a_withdrawal_slipped_in_after_the_read_is_not_overridden() -> None:
    slipped, plain = sorted((uuid4(), uuid4()))

    class WithdrawalAfterRead(ConsentRepositoryFake):
        async def list_latest_granted_c5_records(
            self, after_user_id: UUID | None, limit: int
        ) -> list[ConsentRecord]:  # type: ignore[override]
            batch = list(await super().list_latest_granted_c5_records(after_user_id, limit))
            if any(record.user_id == slipped for record in batch):
                self.records.append(_c5(slipped, granted=False, minutes=5))
            return batch

    consents = WithdrawalAfterRead(_c5(slipped), _c5(plain))
    outbox = OutboxSpy()

    assert _run(consents, outbox) == 1
    assert [record.method for record in consents.of(slipped)] == [
        ConsentMethod.SETTINGS,
        ConsentMethod.SETTINGS,
    ]
    assert [event.payload["user_id"] for event in outbox.events] == [plain]
