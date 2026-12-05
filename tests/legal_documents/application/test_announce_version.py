"""Story 6-8: staff announce a draft 10 calendar days ahead (BRQ-14 A3, 4.6, 4.3; BRQ-01 A22;
BRQ-13 R6)."""

import asyncio
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.common.exceptions.base import ApplicationError
from app.modules.legal_documents.application.use_cases.announce_version import (
    AnnounceVersionUseCase,
)
from app.modules.legal_documents.domain.entities import AdminVersionDetailRecord
from app.modules.legal_documents.domain.exceptions import (
    LegalDocumentAlreadyAnnouncedError,
    LegalDocumentNotDraftError,
    LegalDocumentNotFoundError,
    LegalDocumentNoticeTooShortError,
    LegalDocumentTextsMissingError,
    LegalDocumentVersionNotIncreasingError,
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

TEN_DAYS = NOW + timedelta(days=10)


class Run:
    def __init__(
        self,
        *languages: str,
        status: str = "draft",
        announced_other: bool = False,
        effective: str = "1.0",
    ) -> None:
        self.log = Log()
        self.draft = make_version(version="2.0", status=status)
        rows = [make_version(version=effective), self.draft]
        if announced_other:
            rows.append(make_version(version="1.5", status="announced"))
        self.repository = AdminRepositoryFake(self.log, *rows)
        for language in languages:
            self.repository.add_text(self.draft.id, language)
        self.audit = AuditSpy(self.log)
        self.outbox = OutboxSpy(self.log)
        self.use_case = AnnounceVersionUseCase(
            self.repository,
            self.outbox,
            audit_context(self.audit),
            DB_SESSION,
            UnitOfWorkSpy(self.log),
            clock=lambda: NOW,
        )

    def announce(
        self,
        version_id: UUID | None = None,
        *,
        effective_at: datetime = TEN_DAYS,
        requires_reconsent: bool = True,
    ) -> AdminVersionDetailRecord:
        return asyncio.run(
            self.use_case.execute(
                principal(),
                version_id or self.draft.id,
                effective_at=effective_at,
                requires_reconsent=requires_reconsent,
            )
        )


def test_a_draft_with_kk_and_ru_is_announced_exactly_ten_days_ahead_then_emitted_and_audited() -> (
    None
):
    run = Run("kk", "ru")

    record = run.announce()

    assert run.log.steps == [
        "lock_version",
        "lock_type:privacy_policy",
        "lock_live:privacy_policy",
        "announce",
        "emit:legal_documents.document.published",
        "audit",
        "commit",
    ]
    assert record.version.status == "announced"
    assert record.version.announced_at == NOW
    assert record.version.effective_at == TEN_DAYS
    assert record.version.requires_reconsent is True
    [event] = run.outbox.events
    assert event.version == 1
    assert event.payload == {
        "version_id": run.draft.id,
        "document_type": "privacy_policy",
        "version": "2.0",
        "requires_reconsent": True,
        "announced_at": NOW,
        "effective_at": TEN_DAYS,
    }
    [entry] = run.audit.actions
    assert entry.action == "legal_documents.version.announced"
    assert run.repository.announced_by[run.draft.id] == entry.actor.actor_id
    assert entry.details["status"] == "announced"


def test_requires_reconsent_of_the_request_replaces_the_drafts_value() -> None:
    run = Run("kk", "ru")

    record = run.announce(requires_reconsent=False)

    assert record.version.requires_reconsent is False


@pytest.mark.parametrize(
    ("run", "kwargs", "error"),
    [
        (lambda: Run("kk", "ru", status="effective"), {}, LegalDocumentNotDraftError),
        (lambda: Run("kk", "en"), {}, LegalDocumentTextsMissingError),
        (lambda: Run("ru"), {}, LegalDocumentTextsMissingError),
        (
            lambda: Run("kk", "ru"),
            {"effective_at": TEN_DAYS - timedelta(seconds=1)},
            LegalDocumentNoticeTooShortError,
        ),
        (lambda: Run("kk", "ru", announced_other=True), {}, LegalDocumentAlreadyAnnouncedError),
        # A stale draft below the effective version would replace it through the job.
        (lambda: Run("kk", "ru", effective="3.0"), {}, LegalDocumentVersionNotIncreasingError),
        # The contract order: missing texts are named before a short notice.
        (
            lambda: Run("kk"),
            {"effective_at": NOW},
            LegalDocumentTextsMissingError,
        ),
    ],
)
def test_refusals_write_nothing(
    run: Callable[[], Run], kwargs: dict[str, Any], error: type[ApplicationError]
) -> None:
    current = run()

    with pytest.raises(error):
        current.announce(**kwargs)

    assert "announce" not in current.log.steps
    assert current.outbox.events == [] and current.audit.actions == []
    assert current.log.steps[-1] == "rollback"


def test_an_unknown_version_is_not_found() -> None:
    run = Run("kk", "ru")

    with pytest.raises(LegalDocumentNotFoundError):
        run.announce(uuid4())


def test_the_first_version_of_a_type_without_an_effective_one_can_be_announced() -> None:
    run = Run("kk", "ru", effective="1.0")
    run.repository.versions = {run.draft.id: run.draft}

    record = run.announce()

    assert record.version.status == "announced"
