from collections import defaultdict
from collections.abc import Collection, Mapping

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.legal_documents.domain.entities import CurrentVersionRecord
from app.modules.legal_documents.infrastructure.persistence.sqlalchemy_models import (
    LegalDocumentTextModel,
    LegalDocumentVersionModel,
)

FALLBACK_LANGUAGE = "ru"


class SqlAlchemyLegalDocumentRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_current(
        self, document_types: Collection[str], language: str
    ) -> Mapping[str, CurrentVersionRecord]:
        rows = await self._session.execute(
            select(LegalDocumentVersionModel, LegalDocumentTextModel)
            .join(
                LegalDocumentTextModel,
                LegalDocumentTextModel.version_id == LegalDocumentVersionModel.id,
            )
            .where(
                LegalDocumentVersionModel.status == "effective",
                LegalDocumentVersionModel.document_type.in_(list(document_types)),
                LegalDocumentTextModel.language.in_([language, FALLBACK_LANGUAGE]),
            )
        )
        chosen: dict[str, tuple[LegalDocumentVersionModel, LegalDocumentTextModel]] = {}
        for version, text in rows:
            current = chosen.get(version.document_type)
            if current is None or text.language == language:
                chosen[version.document_type] = (version, text)
        return {
            document_type: CurrentVersionRecord(
                document_type=document_type,
                version=version.version,
                effective_at=version.effective_at,
                requires_reconsent=version.requires_reconsent,
                text_id=text.id,
                title=text.title,
            )
            for document_type, (version, text) in chosen.items()
            if version.effective_at is not None
        }

    async def list_reconsent_versions(
        self, document_types: Collection[str]
    ) -> Mapping[str, list[str]]:
        rows = await self._session.execute(
            select(
                LegalDocumentVersionModel.document_type, LegalDocumentVersionModel.version
            ).where(
                LegalDocumentVersionModel.document_type.in_(list(document_types)),
                LegalDocumentVersionModel.status.in_(["effective", "superseded"]),
                LegalDocumentVersionModel.requires_reconsent.is_(True),
            )
        )
        versions: dict[str, list[str]] = defaultdict(list)
        for document_type, version in rows:
            versions[document_type].append(version)
        return versions

    async def get_effective_version(self, document_type: str) -> str | None:
        return await self._session.scalar(
            select(LegalDocumentVersionModel.version).where(
                LegalDocumentVersionModel.document_type == document_type,
                LegalDocumentVersionModel.status == "effective",
            )
        )
