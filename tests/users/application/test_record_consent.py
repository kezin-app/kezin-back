import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from app.common.contracts.legal_documents import LegalDocumentType
from app.common.exceptions.base import ApplicationError
from app.modules.users.application.dto import ConsentsDto, RecordConsentCommand
from app.modules.users.application.use_cases.record_consent import RecordConsentUseCase
from app.modules.users.domain.entities import ConsentRecord, DocumentVersion
from app.modules.users.domain.enums import ConsentMethod, ConsentType
from app.modules.users.domain.events import CONSENT_CHANGED
from tests.users.fakes import ConsentRepositoryFake, LegalDocumentsFake, OutboxSpy, UnitOfWorkSpy

REGISTERED_AT = datetime(2026, 11, 20, tzinfo=UTC)
NOW = datetime(2026, 11, 27, 12, tzinfo=UTC)
C1_DOCUMENTS = (
    ("terms_of_service", "1.0"),
    ("privacy_policy", "1.0"),
    ("personal_data_consent", "1.0"),
)


def _documents(*pairs: tuple[LegalDocumentType, str]) -> tuple[DocumentVersion, ...]:
    return tuple(DocumentVersion(document_type=type_, version=version) for type_, version in pairs)


def _registered_c1(user_id: UUID) -> ConsentRecord:
    return ConsentRecord(
        id=uuid4(),
        user_id=user_id,
        consent_type=ConsentType.C1,
        granted=True,
        documents=_documents(*C1_DOCUMENTS),  # type: ignore[arg-type]
        method=ConsentMethod.REGISTRATION,
        recorded_at=REGISTERED_AT,
    )


class Scenario:
    def __init__(self, legal_documents: LegalDocumentsFake | None = None) -> None:
        self.user_id = uuid4()
        self.consents = ConsentRepositoryFake(_registered_c1(self.user_id))
        self.legal_documents = legal_documents or LegalDocumentsFake()
        self.outbox = OutboxSpy()
        self.unit_of_work = UnitOfWorkSpy()

    def record(
        self,
        consent_type: ConsentType,
        granted: bool,
        method: ConsentMethod,
        *documents: tuple[LegalDocumentType, str],
    ) -> ConsentsDto:
        use_case = RecordConsentUseCase(
            self.consents, self.legal_documents, self.outbox, self.unit_of_work, clock=lambda: NOW
        )
        return asyncio.run(
            use_case.execute(
                self.user_id,
                RecordConsentCommand(
                    consent_type=consent_type,
                    granted=granted,
                    method=method,
                    documents=_documents(*documents),
                    language="en",
                ),
            )
        )

    def refused(
        self,
        consent_type: ConsentType,
        granted: bool,
        method: ConsentMethod,
        *documents: tuple[LegalDocumentType, str],
    ) -> ApplicationError:
        with pytest.raises(ApplicationError) as raised:
            self.record(consent_type, granted, method, *documents)
        assert len(self.consents.of(self.user_id)) == 1
        assert self.outbox.events == []
        return raised.value


def test_granting_c5_in_settings_appends_a_record_and_emits() -> None:
    scenario = Scenario()

    result = scenario.record(
        ConsentType.C5, True, ConsentMethod.SETTINGS, ("consent_c5_marketing", "1.0")
    )

    assert result.c5.granted is True
    assert result.c5.method is ConsentMethod.SETTINGS
    assert result.c5.documents == _documents(("consent_c5_marketing", "1.0"))
    assert result.c5.changed_at == NOW
    assert result.marketing_max_sends_per_7_days == 2
    assert len(scenario.consents.of(scenario.user_id)) == 2
    assert [event.name for event in scenario.outbox.events] == [CONSENT_CHANGED]
    assert scenario.outbox.events[0].payload["consent_type"] == "c5"
    assert scenario.unit_of_work.commits == 1


def test_withdrawing_c5_by_the_push_link_stores_no_documents() -> None:
    scenario = Scenario()
    scenario.record(ConsentType.C5, True, ConsentMethod.SETTINGS, ("consent_c5_marketing", "1.0"))

    result = scenario.record(
        ConsentType.C5, False, ConsentMethod.PUSH_LINK, ("consent_c5_marketing", "1.0")
    )

    assert (result.c5.granted, result.c5.method, result.c5.documents) == (
        False,
        ConsentMethod.PUSH_LINK,
        (),
    )
    assert len(scenario.outbox.events) == 2


def test_c2_is_granted_with_the_location_text() -> None:
    scenario = Scenario()

    result = scenario.record(
        ConsentType.C2, True, ConsentMethod.SETTINGS, ("consent_c2_location", "1.0")
    )

    assert result.c2.granted is True
    assert result.c2.reset_due_to_text_change is False


def test_withdrawing_c1_requires_deletion_and_is_checked_first() -> None:
    error = Scenario().refused(ConsentType.C1, False, ConsentMethod.PUSH_LINK)

    assert error.code == "CONSENT_WITHDRAWAL_REQUIRES_DELETION"


@pytest.mark.parametrize(
    ("consent_type", "granted", "method"),
    [
        (ConsentType.C5, True, ConsentMethod.PUSH_LINK),
        (ConsentType.C2, False, ConsentMethod.PUSH_LINK),
        (ConsentType.C1, True, ConsentMethod.SETTINGS),
        (ConsentType.C5, True, ConsentMethod.RE_CONSENT),
    ],
)
def test_a_method_that_does_not_fit_is_validation_failed(
    consent_type: ConsentType, granted: bool, method: ConsentMethod
) -> None:
    error = Scenario().refused(consent_type, granted, method, ("consent_c5_marketing", "1.0"))

    assert error.code == "VALIDATION_FAILED"


def test_a_grant_without_documents_is_consent_required() -> None:
    error = Scenario().refused(ConsentType.C5, True, ConsentMethod.SETTINGS)

    assert error.code == "CONSENT_REQUIRED"


def test_a_grant_with_another_text_is_validation_failed() -> None:
    error = Scenario().refused(
        ConsentType.C5, True, ConsentMethod.SETTINGS, ("consent_c2_location", "1.0")
    )

    assert error.code == "VALIDATION_FAILED"


def test_a_grant_on_an_old_version_is_not_current() -> None:
    error = Scenario().refused(
        ConsentType.C5, True, ConsentMethod.SETTINGS, ("consent_c5_marketing", "0.9")
    )

    assert error.code == "DOCUMENT_VERSION_NOT_CURRENT"


def _reconsent_scenario() -> Scenario:
    return Scenario(
        LegalDocumentsFake(
            current={"privacy_policy": "1.1", "terms_of_service": "1.1"},
            baselines={"privacy_policy": "1.1", "terms_of_service": "1.1"},
        )
    )


def test_a_reconsent_accepts_the_pending_versions_and_keeps_a_full_c1_set() -> None:
    scenario = _reconsent_scenario()

    result = scenario.record(
        ConsentType.C1,
        True,
        ConsentMethod.RE_CONSENT,
        ("privacy_policy", "1.1"),
        ("terms_of_service", "1.1"),
    )

    assert result.pending_consents == ()
    assert result.c1.method is ConsentMethod.RE_CONSENT
    assert result.c1.documents == _documents(
        ("terms_of_service", "1.1"), ("privacy_policy", "1.1"), ("personal_data_consent", "1.0")
    )


def test_a_reconsent_that_omits_a_pending_type_is_consent_required() -> None:
    error = _reconsent_scenario().refused(
        ConsentType.C1, True, ConsentMethod.RE_CONSENT, ("privacy_policy", "1.1")
    )

    assert error.code == "CONSENT_REQUIRED"


def test_a_reconsent_with_a_non_c1_document_is_validation_failed() -> None:
    error = _reconsent_scenario().refused(
        ConsentType.C1,
        True,
        ConsentMethod.RE_CONSENT,
        ("privacy_policy", "1.1"),
        ("terms_of_service", "1.1"),
        ("consent_c5_marketing", "1.0"),
    )

    assert error.code == "VALIDATION_FAILED"


def test_a_failed_commit_rolls_back() -> None:
    class FailingCommit(UnitOfWorkSpy):
        async def commit(self) -> None:
            raise RuntimeError("synthetic commit failure")

    scenario = Scenario()
    scenario.unit_of_work = FailingCommit()

    with pytest.raises(RuntimeError):
        scenario.record(
            ConsentType.C5, True, ConsentMethod.SETTINGS, ("consent_c5_marketing", "1.0")
        )

    assert scenario.unit_of_work.rollbacks == 1


def test_the_latest_record_wins_after_a_later_change() -> None:
    scenario = Scenario()
    scenario.record(ConsentType.C5, True, ConsentMethod.SETTINGS, ("consent_c5_marketing", "1.0"))
    later = NOW + timedelta(minutes=1)
    use_case = RecordConsentUseCase(
        scenario.consents,
        scenario.legal_documents,
        scenario.outbox,
        scenario.unit_of_work,
        clock=lambda: later,
    )

    result = asyncio.run(
        use_case.execute(
            scenario.user_id,
            RecordConsentCommand(
                consent_type=ConsentType.C5,
                granted=False,
                method=ConsentMethod.SETTINGS,
                documents=(),
                language="en",
            ),
        )
    )

    assert (result.c5.granted, result.c5.changed_at) == (False, later)


def test_regranting_the_same_version_writes_nothing() -> None:
    scenario = Scenario()
    first = scenario.record(
        ConsentType.C5, True, ConsentMethod.SETTINGS, ("consent_c5_marketing", "1.0")
    )

    again = scenario.record(
        ConsentType.C5, True, ConsentMethod.SETTINGS, ("consent_c5_marketing", "1.0")
    )

    assert again == first
    assert len(scenario.consents.of(scenario.user_id)) == 2
    assert len(scenario.outbox.events) == 1


def test_turning_off_a_consent_that_is_off_writes_nothing() -> None:
    scenario = Scenario()

    never_recorded = scenario.record(ConsentType.C5, False, ConsentMethod.SETTINGS)
    scenario.record(ConsentType.C5, True, ConsentMethod.SETTINGS, ("consent_c5_marketing", "1.0"))
    scenario.record(ConsentType.C5, False, ConsentMethod.PUSH_LINK)
    repeated = scenario.record(ConsentType.C5, False, ConsentMethod.SETTINGS)

    assert (never_recorded.c5.granted, never_recorded.c5.method) == (False, None)
    assert repeated.c5.method is ConsentMethod.PUSH_LINK
    assert [record.method for record in scenario.consents.of(scenario.user_id)][1:] == [
        ConsentMethod.SETTINGS,
        ConsentMethod.PUSH_LINK,
    ]
    assert len(scenario.outbox.events) == 2


def test_a_response_that_shows_the_reset_notice_marks_it_seen() -> None:
    scenario = Scenario()
    reset = ConsentRecord(
        id=uuid4(),
        user_id=scenario.user_id,
        consent_type=ConsentType.C5,
        granted=False,
        documents=_documents(("consent_c5_marketing", "1.1")),
        method=ConsentMethod.TEXT_CHANGED,
        recorded_at=REGISTERED_AT + timedelta(days=1),
    )
    scenario.consents.records.append(reset)

    shown = scenario.record(
        ConsentType.C2, True, ConsentMethod.SETTINGS, ("consent_c2_location", "1.0")
    )
    after = scenario.record(ConsentType.C5, False, ConsentMethod.SETTINGS)

    assert shown.c5.reset_due_to_text_change is True
    assert scenario.consents.seen == [reset.id]
    assert after.c5.reset_due_to_text_change is False
    assert scenario.unit_of_work.commits == 2


def test_a_reconsent_without_a_previous_c1_record_cannot_store_a_partial_set() -> None:
    scenario = _reconsent_scenario()
    scenario.consents.records.clear()

    with pytest.raises(ApplicationError) as raised:
        scenario.record(
            ConsentType.C1,
            True,
            ConsentMethod.RE_CONSENT,
            ("privacy_policy", "1.1"),
            ("terms_of_service", "1.1"),
        )

    assert raised.value.code == "CONSENT_REQUIRED"
    assert scenario.consents.records == []
    assert scenario.outbox.events == []
