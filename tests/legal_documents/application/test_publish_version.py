"""Story 6-9: staff publish the first version of a type at once (BRQ-14 4.6, 4.3; D-25; BRQ-13
R6)."""

import asyncio
from uuid import uuid4

import pytest

from app.modules.legal_documents.application.use_cases.publish_version import (
    PublishVersionUseCase,
)
from app.modules.legal_documents.domain.entities import AdminVersionRecord
from app.modules.legal_documents.domain.exceptions import (
    LegalDocumentNotDraftError,
    LegalDocumentNotFirstVersionError,
    LegalDocumentNotFoundError,
    LegalDocumentTextsMissingError,
)
from tests.legal_documents.admin_fakes import (
    DB_SESSION,
    NOW,
    AdminRepositoryFake,
    AuditSpy,
    Log,
    OutboxSpy,
    UnitOfWorkSpy,
    audit_context,
    make_version,
    principal,
)

C5 = "consent_c5_marketing"


class Run:
    def __init__(self, *others: AdminVersionRecord, languages: tuple[str, ...] = ("kk", "ru")):
        self.log = Log()
        self.draft = make_version(C5, "1.0", "draft", requires_reconsent=True)
        self.repository = AdminRepositoryFake(self.log, self.draft, *others)
        for language in languages:
            self.repository.add_text(self.draft.id, language)
        self.audit = AuditSpy(self.log)
        self.outbox = OutboxSpy(self.log)
        self.use_case = PublishVersionUseCase(
            self.repository,
            self.outbox,
            audit_context(self.audit),
            DB_SESSION,
            UnitOfWorkSpy(self.log),
            clock=lambda: NOW,
        )


def test_the_first_version_takes_effect_now_and_emits_took_effect_without_a_superseded_one() -> (
    None
):
    run = Run(make_version(C5, "0.9", "superseded"))

    record = asyncio.run(run.use_case.execute(principal(), run.draft.id))

    assert run.log.steps == [
        "lock_version",
        f"lock_type:{C5}",
        f"lock_live:{C5}",
        "publish",
        "emit:legal_documents.document.took_effect",
        "audit",
        "commit",
    ]
    assert record.version.status == "effective"
    assert record.version.effective_at == NOW
    [event] = run.outbox.events
    assert event.version == 1
    assert event.payload == {
        "version_id": run.draft.id,
        "document_type": C5,
        "version": "1.0",
        "requires_reconsent": True,
        "effective_at": NOW,
        "superseded_version": None,
    }
    [entry] = run.audit.actions
    assert entry.action == "legal_documents.version.published"
    assert entry.details == {
        "document_type": C5,
        "version": "1.0",
        "status": "effective",
        "requires_reconsent": True,
    }


@pytest.mark.parametrize("status", ["effective", "announced"])
def test_a_type_with_an_effective_or_announced_version_must_announce(status: str) -> None:
    run = Run(make_version(C5, "0.5", status))

    with pytest.raises(LegalDocumentNotFirstVersionError):
        asyncio.run(run.use_case.execute(principal(), run.draft.id))

    assert "publish" not in run.log.steps
    assert run.outbox.events == [] and run.audit.actions == []


def test_not_first_version_is_named_before_missing_texts() -> None:
    run = Run(make_version(C5, "0.5"), languages=("kk",))

    with pytest.raises(LegalDocumentNotFirstVersionError):
        asyncio.run(run.use_case.execute(principal(), run.draft.id))


@pytest.mark.parametrize("languages", [("kk",), ("ru", "en"), ()])
def test_kk_and_ru_are_required(languages: tuple[str, ...]) -> None:
    run = Run(languages=languages)

    with pytest.raises(LegalDocumentTextsMissingError):
        asyncio.run(run.use_case.execute(principal(), run.draft.id))
    assert run.log.steps[-1] == "rollback"


def test_a_non_draft_and_an_unknown_version_are_refused() -> None:
    effective = make_version(C5, "0.5")
    run = Run(effective)

    with pytest.raises(LegalDocumentNotDraftError):
        asyncio.run(run.use_case.execute(principal(), effective.id))
    with pytest.raises(LegalDocumentNotFoundError):
        asyncio.run(run.use_case.execute(principal(), uuid4()))
