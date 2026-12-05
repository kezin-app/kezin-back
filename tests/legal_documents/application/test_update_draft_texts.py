"""Story 6-7: staff write a draft's text in one language (BRQ-14 S2 step 2, R4, 4.3; BRQ-13
R6)."""

import asyncio
from uuid import UUID, uuid4

import pytest

from app.modules.legal_documents.application.use_cases.update_draft_texts import (
    UpdateDraftTextsUseCase,
)
from app.modules.legal_documents.domain.entities import AdminVersionDetailRecord
from app.modules.legal_documents.domain.exceptions import (
    LegalDocumentNotDraftError,
    LegalDocumentNotFoundError,
)
from tests.legal_documents.admin_fakes import (
    DB_SESSION,
    NOW,
    AdminRepositoryFake,
    AuditSpy,
    Log,
    UnitOfWorkSpy,
    audit_context,
    make_version,
    principal,
)

BODY = "Secret-free but long body " * 10


def _use_case(
    repository: AdminRepositoryFake, log: Log
) -> tuple[UpdateDraftTextsUseCase, AuditSpy]:
    audit = AuditSpy(log)
    return (
        UpdateDraftTextsUseCase(
            repository, audit_context(audit), DB_SESSION, UnitOfWorkSpy(log), clock=lambda: NOW
        ),
        audit,
    )


def _write(
    use_case: UpdateDraftTextsUseCase, version_id: UUID, language: str = "kk", title: str = "T"
) -> AdminVersionDetailRecord:
    return asyncio.run(
        use_case.execute(
            principal(), version_id, language=language, title=title, summary="S", body=BODY
        )
    )


def test_a_draft_text_is_written_under_the_row_lock_and_audited_without_the_body() -> None:
    log = Log()
    draft = make_version(version="2.0", status="draft")
    repository = AdminRepositoryFake(log, draft)
    use_case, audit = _use_case(repository, log)

    record = _write(use_case, draft.id)

    assert log.steps == ["lock_version", "upsert:kk", "audit", "commit"]
    [text] = record.texts
    assert (text.language, text.title, text.is_authoritative, text.updated_at) == (
        "kk",
        "T",
        True,
        NOW,
    )
    [entry] = audit.actions
    assert entry.action == "legal_documents.version.text_updated"
    assert entry.details == {
        "document_type": "privacy_policy",
        "version": "2.0",
        "language": "kk",
        "status": "draft",
    }
    assert BODY not in repr(entry)


def test_a_rewrite_keeps_the_public_document_id() -> None:
    log = Log()
    draft = make_version(version="2.0", status="draft")
    repository = AdminRepositoryFake(log, draft)
    use_case, _ = _use_case(repository, log)

    first = _write(use_case, draft.id, "en", "One")
    second = _write(use_case, draft.id, "en", "Two")

    assert first.texts[0].document_id == second.texts[0].document_id
    assert second.texts[0].title == "Two"
    assert second.texts[0].is_authoritative is False


@pytest.mark.parametrize("status", ["announced", "effective", "superseded"])
def test_a_version_past_the_draft_stage_is_not_edited(status: str) -> None:
    log = Log()
    version = make_version(version="1.0", status=status)
    repository = AdminRepositoryFake(log, version)
    use_case, audit = _use_case(repository, log)

    with pytest.raises(LegalDocumentNotDraftError):
        _write(use_case, version.id)

    assert log.steps == ["lock_version", "rollback"]
    assert audit.actions == []


def test_an_unknown_version_is_not_found() -> None:
    log = Log()
    use_case, _ = _use_case(AdminRepositoryFake(log), log)

    with pytest.raises(LegalDocumentNotFoundError):
        _write(use_case, uuid4())
