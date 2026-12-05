"""Story 6-6: staff list and read versions, drafts included, and create a draft (BRQ-14 4.6,
4.7, R6; BRQ-13 R6)."""

import asyncio
from uuid import uuid4

import pytest

from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import PaginationParams
from app.modules.legal_documents.application.use_cases.create_version import CreateVersionUseCase
from app.modules.legal_documents.application.use_cases.get_admin_version import (
    GetAdminVersionUseCase,
)
from app.modules.legal_documents.application.use_cases.list_admin_versions import (
    ListAdminVersionsUseCase,
)
from app.modules.legal_documents.domain.exceptions import (
    LegalDocumentNotFoundError,
    LegalDocumentVersionExistsError,
    LegalDocumentVersionNotIncreasingError,
)
from app.modules.legal_documents.domain.rules.lifecycle import is_increasing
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


def _create(repository: AdminRepositoryFake, log: Log) -> tuple[CreateVersionUseCase, AuditSpy]:
    audit = AuditSpy(log)
    use_case = CreateVersionUseCase(
        repository, audit_context(audit), DB_SESSION, UnitOfWorkSpy(log), clock=lambda: NOW
    )
    return use_case, audit


@pytest.mark.parametrize(
    ("candidate", "existing", "expected"),
    [
        ("1.1", ["1.0"], True),
        ("1.10", ["1.9"], True),
        ("2.0", ["1.10", "1.2"], True),
        ("1.9", ["1.10"], False),
        ("1.0", ["1.0"], False),
        ("1.00", ["1.0"], False),
        ("0.1", [], True),
    ],
)
def test_a_version_must_be_numerically_greater_than_every_existing_one(
    candidate: str, existing: list[str], expected: bool
) -> None:
    assert is_increasing(candidate, existing) is expected


def test_a_draft_is_created_under_the_type_lock_with_the_principal_as_author_and_audit_last() -> (
    None
):
    log = Log()
    repository = AdminRepositoryFake(log, make_version(version="1.0"))
    use_case, audit = _create(repository, log)
    staff = principal()

    record = asyncio.run(
        use_case.execute(
            staff, document_type="privacy_policy", version="1.1", requires_reconsent=True
        )
    )

    assert log.steps == ["lock_type:privacy_policy", "insert", "audit", "commit"]
    assert record.version.status == "draft"
    assert record.version.requires_reconsent is True
    assert record.texts == ()
    assert repository.created_by[record.version.id] == staff.user_id
    [entry] = audit.actions
    assert entry.action == "legal_documents.version.created"
    assert entry.object_type == "legal_document_version"
    assert entry.object_id == record.version.id
    assert entry.actor.actor_id == staff.user_id
    assert entry.details == {
        "document_type": "privacy_policy",
        "version": "1.1",
        "status": "draft",
        "requires_reconsent": True,
    }


def test_an_existing_number_is_refused_before_the_increase_rule_and_nothing_is_written() -> None:
    log = Log()
    repository = AdminRepositoryFake(
        log, make_version(version="1.0"), make_version(version="1.1", status="draft")
    )
    use_case, audit = _create(repository, log)

    with pytest.raises(LegalDocumentVersionExistsError):
        asyncio.run(
            use_case.execute(
                principal(), document_type="privacy_policy", version="1.0", requires_reconsent=False
            )
        )

    assert log.steps == ["lock_type:privacy_policy", "rollback"]
    assert audit.actions == []


def test_a_number_equal_by_value_is_an_existing_version() -> None:
    log = Log()
    repository = AdminRepositoryFake(log, make_version(version="1.0"))
    use_case, _ = _create(repository, log)

    with pytest.raises(LegalDocumentVersionExistsError):
        asyncio.run(
            use_case.execute(
                principal(),
                document_type="privacy_policy",
                version="01.00",
                requires_reconsent=False,
            )
        )


def test_a_number_below_a_draft_of_the_type_is_not_increasing() -> None:
    log = Log()
    repository = AdminRepositoryFake(
        log, make_version(version="1.0"), make_version(version="1.2", status="draft")
    )
    use_case, _ = _create(repository, log)

    with pytest.raises(LegalDocumentVersionNotIncreasingError):
        asyncio.run(
            use_case.execute(
                principal(), document_type="privacy_policy", version="1.1", requires_reconsent=False
            )
        )
    assert "insert" not in log.steps


def test_another_type_does_not_count_for_the_increase_rule() -> None:
    log = Log()
    repository = AdminRepositoryFake(log, make_version("terms_of_service", "5.0"))
    use_case, _ = _create(repository, log)

    record = asyncio.run(
        use_case.execute(
            principal(), document_type="privacy_policy", version="1.0", requires_reconsent=False
        )
    )

    assert record.version.version == "1.0"


def test_staff_read_a_draft_and_an_unknown_id_is_not_found() -> None:
    log = Log()
    draft = make_version(version="2.0", status="draft")
    repository = AdminRepositoryFake(log, draft)
    repository.add_text(draft.id, "ru")
    repository.add_text(draft.id, "kk")

    record = asyncio.run(GetAdminVersionUseCase(repository).execute(draft.id))

    assert record.version.status == "draft"
    assert [text.language for text in record.texts] == ["kk", "ru"]
    assert record.version.languages == ("kk", "ru")
    with pytest.raises(LegalDocumentNotFoundError):
        asyncio.run(GetAdminVersionUseCase(repository).execute(uuid4()))


def test_the_list_includes_drafts_and_refuses_an_unknown_sort_key() -> None:
    log = Log()
    repository = AdminRepositoryFake(
        log, make_version(version="1.0"), make_version(version="1.1", status="draft")
    )
    use_case = ListAdminVersionsUseCase(repository)

    page = asyncio.run(
        use_case.execute(
            PaginationParams(sort_key="created_at"), document_type=None, status="draft"
        )
    )
    assert [item.version for item in page.items] == ["1.1"]
    assert page.pagination.total_items == 1

    with pytest.raises(InvalidSortKeyError):
        asyncio.run(
            use_case.execute(PaginationParams(sort_key="version"), document_type=None, status=None)
        )
