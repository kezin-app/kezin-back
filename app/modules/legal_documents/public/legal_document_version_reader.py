"""`LegalDocumentVersionReader` over the legal_documents tables (`_ports.md`; BRQ-01 S5.1, S6,
A22, R9; BRQ-14 S2.3, A3, AC6; BRQ-10 A8).

The current version is the stored `effective` row (never computed from `effective_at`). The text
is in the requested language, else in `ru`. A type with no effective version is a defect (the seed
guarantees one) and raises `InvalidDependencyStateError` (503 `DEPENDENCY_UNAVAILABLE`), not a bare
`LookupError` that would surface as a 500. A database failure fails closed with
`DEPENDENCY_UNAVAILABLE`; the reader never answers with default figures.
"""

from collections.abc import Awaitable, Collection, Mapping
from typing import TypeVar, cast, get_args

from sqlalchemy.exc import SQLAlchemyError

from app.common.contracts.legal_documents import LegalDocumentType, LegalDocumentVersion
from app.common.exceptions.base import DependencyUnavailableError, InvalidDependencyStateError
from app.modules.legal_documents.domain.entities import CurrentVersionRecord
from app.modules.legal_documents.domain.interfaces.repositories import LegalDocumentRepository
from app.modules.legal_documents.domain.rules.versions import latest_version

_DEPENDENCY = "database"
_DEPENDENCY_NAME = "legal_documents"
_DOCUMENT_TYPES: frozenset[str] = frozenset(get_args(LegalDocumentType))
_T = TypeVar("_T")


class LegalDocumentsVersionReader:
    def __init__(self, repository: LegalDocumentRepository) -> None:
        self._repository = repository

    async def get_current_version(
        self, document_type: LegalDocumentType, language: str = "ru"
    ) -> LegalDocumentVersion:
        versions = await self.get_current_versions([document_type], language)
        return versions[document_type]

    async def get_current_versions(
        self, document_types: Collection[LegalDocumentType], language: str
    ) -> Mapping[str, LegalDocumentVersion]:
        records = await _guarded(self._repository.list_current(document_types, language))
        missing = sorted(set(document_types) - set(records))
        if missing:
            raise InvalidDependencyStateError(_DEPENDENCY_NAME)
        return {document_type: _to_version(record) for document_type, record in records.items()}

    async def get_reconsent_baselines(
        self, document_types: Collection[LegalDocumentType]
    ) -> Mapping[str, str]:
        candidates = await _guarded(self._repository.list_reconsent_versions(document_types))
        baselines: dict[str, str] = {}
        for document_type, versions in candidates.items():
            highest = latest_version(versions)
            if highest is not None:
                baselines[document_type] = highest
        return baselines

    async def is_current(self, document_type: LegalDocumentType, version: str) -> bool:
        if document_type not in _DOCUMENT_TYPES:
            return False
        effective = await _guarded(self._repository.get_effective_version(document_type))
        return effective is not None and effective == version


def _to_version(record: CurrentVersionRecord) -> LegalDocumentVersion:
    return LegalDocumentVersion(
        document_id=record.text_id,
        document_type=cast(LegalDocumentType, record.document_type),
        version=record.version,
        effective_at=record.effective_at,
        requires_reconsent=record.requires_reconsent,
        title=record.title,
    )


async def _guarded(call: Awaitable[_T]) -> _T:
    try:
        return await call
    except SQLAlchemyError as error:
        raise DependencyUnavailableError(_DEPENDENCY) from error
