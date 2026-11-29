import asyncio
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import BaseListRequest
from app.modules.legal_documents.application.dto import OperatorDto
from app.modules.legal_documents.application.use_cases.get_document import GetDocumentUseCase
from app.modules.legal_documents.application.use_cases.list_current_documents import (
    ListCurrentDocumentsUseCase,
)
from app.modules.legal_documents.domain.entities import DocumentDetailRecord, DocumentSummaryRecord
from app.modules.legal_documents.domain.exceptions import LegalDocumentNotFoundError

NOW = datetime(2026, 11, 1, tzinfo=UTC)


class QueryFake:
    def __init__(self, detail: DocumentDetailRecord | None = None) -> None:
        self.calls: list[dict[str, object]] = []
        self._detail = detail

    async def list_current_documents(
        self, **kwargs: object
    ) -> tuple[list[DocumentSummaryRecord], int]:
        self.calls.append(kwargs)
        return [], 41

    async def get_document(self, document_id: object) -> DocumentDetailRecord | None:
        return self._detail


def _params(**values: object) -> BaseListRequest:
    return BaseListRequest.model_validate({"sort_key": "document_type", **values})


def test_the_list_passes_filters_and_builds_the_page() -> None:
    repository = QueryFake()
    use_case = ListCurrentDocumentsUseCase(repository)

    page = asyncio.run(
        use_case.execute(
            _params(page_number=2, limit=20), language="kk", document_type="privacy_policy"
        )
    )

    assert repository.calls[0]["language"] == "kk"
    assert repository.calls[0]["document_type"] == "privacy_policy"
    assert repository.calls[0]["offset"] == 20
    assert (page.pagination.page, page.pagination.total_items, page.pagination.total_pages) == (
        2,
        41,
        3,
    )


def test_an_unknown_sort_key_is_refused() -> None:
    use_case = ListCurrentDocumentsUseCase(QueryFake())

    with pytest.raises(InvalidSortKeyError):
        asyncio.run(
            use_case.execute(_params(sort_key="version"), language=None, document_type=None)
        )


def test_a_missing_document_is_not_found() -> None:
    use_case = GetDocumentUseCase(QueryFake(), OperatorDto("Name", "a@b.test"))

    with pytest.raises(LegalDocumentNotFoundError):
        asyncio.run(use_case.execute(uuid4()))


def test_the_operator_comes_from_the_settings_given() -> None:
    detail = DocumentDetailRecord(
        uuid4(),
        "privacy_policy",
        "kk",
        "1.0",
        "effective",
        "T",
        "S",
        "B",
        None,
        NOW,
        None,
        False,
        True,
        (),
    )
    use_case = GetDocumentUseCase(QueryFake(detail), OperatorDto("Operator", "op@example.test"))

    result = asyncio.run(use_case.execute(detail.document_id))

    assert result.document is detail
    assert result.operator == OperatorDto("Operator", "op@example.test")


def test_the_versions_list_filters_by_an_explicit_language_only() -> None:
    from app.modules.legal_documents.application.use_cases.list_versions import ListVersionsUseCase

    class VersionsFake(QueryFake):
        async def list_versions(self, **kwargs: object) -> tuple[list[DocumentSummaryRecord], int]:
            self.calls.append(kwargs)
            return [], 0

    repository = VersionsFake()
    use_case = ListVersionsUseCase(repository)
    params = BaseListRequest.model_validate({"sort_key": "version"})

    asyncio.run(use_case.execute(params, language="kk", document_type=None, status="superseded"))
    asyncio.run(use_case.execute(params, language=None, document_type=None, status=None))

    assert repository.calls[0]["language_filter"] is True
    assert repository.calls[0]["status"] == "superseded"
    assert repository.calls[1]["language_filter"] is False


def test_the_versions_list_refuses_an_unknown_sort_key() -> None:
    from app.modules.legal_documents.application.use_cases.list_versions import ListVersionsUseCase

    with pytest.raises(InvalidSortKeyError):
        asyncio.run(
            ListVersionsUseCase(QueryFake()).execute(
                _params(sort_key="document_type"), language=None, document_type=None, status=None
            )
        )
