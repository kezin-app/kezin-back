from dataclasses import dataclass

from app.common.pagination.schemas import PaginationMeta
from app.modules.legal_documents.domain.entities import (
    DocumentDetailRecord,
    DocumentSummaryRecord,
)


@dataclass(frozen=True)
class DocumentPageDto:
    items: tuple[DocumentSummaryRecord, ...]
    pagination: PaginationMeta


@dataclass(frozen=True)
class OperatorDto:
    name: str
    contact_email: str


@dataclass(frozen=True)
class DocumentDto:
    document: DocumentDetailRecord
    operator: OperatorDto
