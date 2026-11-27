import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from app.common.contracts.legal_documents import LegalDocumentType
from app.modules.users.application.dto import ConsentsDto, ConsentStateDto
from app.modules.users.application.use_cases.get_consents import GetConsentsUseCase
from app.modules.users.domain.entities import ConsentRecord, DocumentVersion
from app.modules.users.domain.enums import ConsentMethod, ConsentType
from tests.users.fakes import ConsentRepositoryFake, LegalDocumentsFake, UnitOfWorkSpy

REGISTERED_AT = datetime(2026, 11, 20, tzinfo=UTC)
NOW = datetime(2026, 11, 27, 12, tzinfo=UTC)


def _documents(*pairs: tuple[LegalDocumentType, str]) -> tuple[DocumentVersion, ...]:
    return tuple(DocumentVersion(document_type=type_, version=version) for type_, version in pairs)


def _record(
    user_id: UUID,
    consent_type: ConsentType,
    granted: bool,
    method: ConsentMethod,
    documents: tuple[DocumentVersion, ...],
    minutes: int = 0,
) -> ConsentRecord:
    return ConsentRecord(
        id=uuid4(),
        user_id=user_id,
        consent_type=consent_type,
        granted=granted,
        documents=documents,
        method=method,
        recorded_at=REGISTERED_AT + timedelta(minutes=minutes),
    )


def _c1(user_id: UUID) -> ConsentRecord:
    return _record(
        user_id,
        ConsentType.C1,
        True,
        ConsentMethod.REGISTRATION,
        _documents(
            ("terms_of_service", "1.0"), ("privacy_policy", "1.0"), ("personal_data_consent", "1.0")
        ),
    )


def _run(
    user_id: UUID,
    consents: ConsentRepositoryFake,
    unit_of_work: UnitOfWorkSpy,
    legal_documents: LegalDocumentsFake | None = None,
) -> ConsentsDto:
    use_case = GetConsentsUseCase(
        consents, legal_documents or LegalDocumentsFake(), unit_of_work, clock=lambda: NOW
    )
    return asyncio.run(use_case.execute(user_id, "kk"))


def test_a_registered_user_reads_c1_and_never_recorded_c2_c5() -> None:
    user_id = uuid4()
    consents = ConsentRepositoryFake(_c1(user_id))
    unit_of_work = UnitOfWorkSpy()

    result = _run(user_id, consents, unit_of_work)

    assert result.c1.granted is True
    assert result.c1.method is ConsentMethod.REGISTRATION
    never = ConsentStateDto(
        granted=False, documents=(), changed_at=None, method=None, reset_due_to_text_change=False
    )
    assert (result.c2, result.c5) == (never, never)
    assert result.pending_consents == ()
    assert result.marketing_max_sends_per_7_days == 2
    assert unit_of_work.commits == 0


def test_pending_consents_list_the_newer_reconsent_version() -> None:
    user_id = uuid4()
    consents = ConsentRepositoryFake(_c1(user_id))

    result = _run(
        user_id,
        consents,
        UnitOfWorkSpy(),
        LegalDocumentsFake(current={"privacy_policy": "1.1"}, baselines={"privacy_policy": "1.1"}),
    )

    assert [(item.consent_type, item.document) for item in result.pending_consents] == [
        (ConsentType.C1, DocumentVersion(document_type="privacy_policy", version="1.1"))
    ]
    assert result.pending_consents[0].title == "privacy_policy (kk)"


def test_the_c5_reset_notice_is_shown_once_and_marked_seen() -> None:
    user_id = uuid4()
    reset = _record(
        user_id,
        ConsentType.C5,
        False,
        ConsentMethod.TEXT_CHANGED,
        _documents(("consent_c5_marketing", "1.1")),
        minutes=5,
    )
    consents = ConsentRepositoryFake(_c1(user_id), reset)
    unit_of_work = UnitOfWorkSpy()

    first = _run(user_id, consents, unit_of_work)
    second = _run(user_id, consents, unit_of_work)

    assert first.c5.reset_due_to_text_change is True
    assert first.c5.method is ConsentMethod.TEXT_CHANGED
    assert second.c5.reset_due_to_text_change is False
    assert consents.seen == [reset.id]
    assert unit_of_work.commits == 1
