from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.common.contracts.legal_documents import LegalDocumentType
from app.modules.users.domain.entities import ConsentRecord, DocumentVersion
from app.modules.users.domain.enums import ConsentMethod, ConsentType
from app.modules.users.domain.rules.consent_changes import (
    grant_document_problem,
    is_allowed_change,
    is_c1_withdrawal,
    is_full_c1_set,
    is_reset_notice_due,
    is_unchanged_state,
    merge_reconsent_documents,
    needs_text_change_reset,
)
from app.modules.users.domain.rules.registration_documents import DocumentSetProblem

AT = datetime(2026, 11, 27, tzinfo=UTC)


def _documents(*pairs: tuple[LegalDocumentType, str]) -> tuple[DocumentVersion, ...]:
    return tuple(DocumentVersion(document_type=type_, version=version) for type_, version in pairs)


def _c5(
    *,
    granted: bool = True,
    version: str = "1.0",
    method: ConsentMethod = ConsentMethod.SETTINGS,
    seen_at: datetime | None = None,
) -> ConsentRecord:
    return ConsentRecord(
        id=uuid4(),
        user_id=uuid4(),
        consent_type=ConsentType.C5,
        granted=granted,
        documents=_documents(("consent_c5_marketing", version)),
        method=method,
        recorded_at=AT,
        reset_notice_seen_at=seen_at,
    )


def test_only_c1_false_is_a_withdrawal_by_deletion() -> None:
    assert is_c1_withdrawal(ConsentType.C1, False)
    assert not is_c1_withdrawal(ConsentType.C1, True)
    assert not is_c1_withdrawal(ConsentType.C5, False)


@pytest.mark.parametrize(
    ("consent_type", "granted", "method", "allowed"),
    [
        (ConsentType.C2, True, ConsentMethod.SETTINGS, True),
        (ConsentType.C2, False, ConsentMethod.SETTINGS, True),
        (ConsentType.C5, True, ConsentMethod.SETTINGS, True),
        (ConsentType.C5, False, ConsentMethod.SETTINGS, True),
        (ConsentType.C5, False, ConsentMethod.PUSH_LINK, True),
        (ConsentType.C1, True, ConsentMethod.RE_CONSENT, True),
        (ConsentType.C5, True, ConsentMethod.PUSH_LINK, False),
        (ConsentType.C2, False, ConsentMethod.PUSH_LINK, False),
        (ConsentType.C1, True, ConsentMethod.SETTINGS, False),
        (ConsentType.C5, True, ConsentMethod.RE_CONSENT, False),
        (ConsentType.C2, True, ConsentMethod.RE_CONSENT, False),
    ],
)
def test_methods_fit_the_type_and_direction(
    consent_type: ConsentType, granted: bool, method: ConsentMethod, allowed: bool
) -> None:
    assert is_allowed_change(consent_type, granted, method) is allowed


@pytest.mark.parametrize(
    ("consent_type", "documents", "problem"),
    [
        (ConsentType.C5, _documents(("consent_c5_marketing", "1.0")), None),
        (ConsentType.C2, _documents(("consent_c2_location", "1.0")), None),
        (ConsentType.C5, (), DocumentSetProblem.MISSING),
        (ConsentType.C2, (), DocumentSetProblem.MISSING),
        (
            ConsentType.C5,
            _documents(("consent_c5_marketing", "1.0"), ("consent_c5_marketing", "1.0")),
            DocumentSetProblem.MALFORMED,
        ),
        (ConsentType.C5, _documents(("consent_c2_location", "1.0")), DocumentSetProblem.MALFORMED),
        (ConsentType.C2, _documents(("terms_of_service", "1.0")), DocumentSetProblem.MALFORMED),
    ],
)
def test_c2_and_c5_grants_list_exactly_their_text(
    consent_type: ConsentType,
    documents: tuple[DocumentVersion, ...],
    problem: DocumentSetProblem | None,
) -> None:
    assert grant_document_problem(consent_type, documents, ()) is problem


def test_a_c1_reconsent_lists_every_pending_type_and_only_c1_types() -> None:
    pending: tuple[LegalDocumentType, ...] = ("privacy_policy", "terms_of_service")

    assert (
        grant_document_problem(
            ConsentType.C1,
            _documents(("privacy_policy", "1.1"), ("terms_of_service", "1.1")),
            pending,
        )
        is None
    )
    assert (
        grant_document_problem(ConsentType.C1, _documents(("privacy_policy", "1.1")), pending)
        is DocumentSetProblem.MISSING
    )
    assert (
        grant_document_problem(
            ConsentType.C1,
            _documents(("privacy_policy", "1.1"), ("consent_c5_marketing", "1.0")),
            pending,
        )
        is DocumentSetProblem.MALFORMED
    )
    assert grant_document_problem(ConsentType.C1, (), ()) is DocumentSetProblem.MISSING


def test_the_reconsent_record_keeps_the_full_c1_set_with_the_new_versions() -> None:
    previous = _documents(
        ("terms_of_service", "1.0"), ("privacy_policy", "1.0"), ("personal_data_consent", "1.0")
    )

    assert merge_reconsent_documents(previous, _documents(("privacy_policy", "1.1"))) == _documents(
        ("terms_of_service", "1.0"), ("privacy_policy", "1.1"), ("personal_data_consent", "1.0")
    )
    assert merge_reconsent_documents(None, _documents(("privacy_policy", "1.1"))) == _documents(
        ("privacy_policy", "1.1"),
    )


def test_the_reset_notice_is_due_until_seen() -> None:
    assert is_reset_notice_due(_c5(granted=False, method=ConsentMethod.TEXT_CHANGED))
    assert not is_reset_notice_due(
        _c5(granted=False, method=ConsentMethod.TEXT_CHANGED, seen_at=AT)
    )
    assert not is_reset_notice_due(_c5(granted=False, method=ConsentMethod.PUSH_LINK))
    assert not is_reset_notice_due(None)


def test_a_text_change_closes_only_grants_on_an_older_text() -> None:
    assert needs_text_change_reset(_c5(version="1.0"), "1.1")
    assert needs_text_change_reset(_c5(version="1.9"), "1.10")
    assert not needs_text_change_reset(_c5(version="1.1"), "1.1")
    assert not needs_text_change_reset(_c5(version="1.2"), "1.1")
    assert not needs_text_change_reset(_c5(granted=False, version="1.0"), "1.1")


def test_a_c1_record_lists_every_c1_type() -> None:
    full = _documents(
        ("terms_of_service", "1.0"), ("privacy_policy", "1.1"), ("personal_data_consent", "1.0")
    )

    assert is_full_c1_set(full)
    assert not is_full_c1_set(full[:2])
    assert not is_full_c1_set(())


def test_an_unchanged_state_is_the_same_granted_and_documents() -> None:
    granted = _c5(version="1.0")
    same = _documents(("consent_c5_marketing", "1.0"))

    assert is_unchanged_state(granted, True, same)
    assert not is_unchanged_state(granted, True, _documents(("consent_c5_marketing", "1.1")))
    assert not is_unchanged_state(granted, False, ())
    assert is_unchanged_state(_c5(granted=False), False, ())
    assert not is_unchanged_state(_c5(granted=False), True, same)
    assert is_unchanged_state(None, False, ())
    assert not is_unchanged_state(None, True, same)
