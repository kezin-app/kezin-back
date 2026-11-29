from collections import defaultdict
from collections.abc import Collection, Mapping
from datetime import datetime
from uuid import UUID

from sqlalchemy import ColumnElement, Integer, cast, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.pagination.schemas import SortingMethod
from app.modules.legal_documents.domain.entities import (
    CurrentVersionRecord,
    DocumentDetailRecord,
    DocumentSummaryRecord,
    TranslationRecord,
    UpcomingRecord,
    VersionRow,
)
from app.modules.legal_documents.domain.rules.documents import PUBLIC_STATUSES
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


class SqlAlchemyLegalDocumentQueryRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_current_documents(
        self,
        *,
        document_type: str | None,
        language: str,
        sort_key: str,
        sorting_method: SortingMethod,
        offset: int,
        limit: int,
    ) -> tuple[list[DocumentSummaryRecord], int]:
        version = LegalDocumentVersionModel
        conditions = [version.status == "effective"]
        if document_type is not None:
            conditions.append(version.document_type == document_type)
        total = await self._session.scalar(
            select(func.count()).select_from(version).where(*conditions)
        )
        sort_columns = {
            "document_type": version.document_type,
            "effective_at": version.effective_at,
        }
        column = sort_columns[sort_key]
        order = column.asc() if sorting_method == SortingMethod.ASC else column.desc()
        versions = (
            await self._session.scalars(
                select(version)
                .where(*conditions)
                .order_by(order, version.id)
                .offset(offset)
                .limit(limit)
            )
        ).all()
        types = [row.document_type for row in versions]
        announced = (
            {
                row.document_type: row
                for row in (
                    await self._session.scalars(
                        select(version).where(
                            version.status == "announced", version.document_type.in_(types)
                        )
                    )
                ).all()
            }
            if types
            else {}
        )
        texts = await self._texts_for(
            [row.id for row in versions] + [row.id for row in announced.values()], language
        )
        items: list[DocumentSummaryRecord] = []
        for row in versions:
            text = texts.get(row.id)
            if text is None or row.effective_at is None:
                continue
            next_row = announced.get(row.document_type)
            next_text = None if next_row is None else texts.get(next_row.id)
            upcoming = None
            if (
                next_row is not None
                and next_text is not None
                and next_row.announced_at is not None
                and next_row.effective_at is not None
            ):
                upcoming = UpcomingRecord(
                    document_id=next_text.id,
                    version=next_row.version,
                    announced_at=next_row.announced_at,
                    effective_at=next_row.effective_at,
                    requires_reconsent=next_row.requires_reconsent,
                )
            items.append(
                DocumentSummaryRecord(
                    document_id=text.id,
                    document_type=row.document_type,
                    language=text.language,
                    version=row.version,
                    status=row.status,
                    title=text.title,
                    effective_at=row.effective_at,
                    is_authoritative=text.is_authoritative,
                    upcoming=upcoming,
                )
            )
        return items, int(total or 0)

    async def _texts_for(
        self, version_ids: list[UUID], language: str
    ) -> dict[UUID, LegalDocumentTextModel]:
        if not version_ids:
            return {}
        rows = await self._session.scalars(
            select(LegalDocumentTextModel).where(
                LegalDocumentTextModel.version_id.in_(version_ids),
                LegalDocumentTextModel.language.in_([language, FALLBACK_LANGUAGE]),
            )
        )
        chosen: dict[UUID, LegalDocumentTextModel] = {}
        for text in rows:
            current = chosen.get(text.version_id)
            if current is None or text.language == language:
                chosen[text.version_id] = text
        return chosen

    async def get_document(self, document_id: UUID) -> DocumentDetailRecord | None:
        row = (
            await self._session.execute(
                select(LegalDocumentTextModel, LegalDocumentVersionModel)
                .join(
                    LegalDocumentVersionModel,
                    LegalDocumentVersionModel.id == LegalDocumentTextModel.version_id,
                )
                .where(
                    LegalDocumentTextModel.id == document_id,
                    LegalDocumentVersionModel.status != "draft",
                )
            )
        ).one_or_none()
        if row is None:
            return None
        text, version = row
        if version.effective_at is None:
            return None
        others = (
            await self._session.scalars(
                select(LegalDocumentTextModel)
                .where(
                    LegalDocumentTextModel.version_id == version.id,
                    LegalDocumentTextModel.id != text.id,
                )
                .order_by(LegalDocumentTextModel.language)
            )
        ).all()
        return DocumentDetailRecord(
            document_id=text.id,
            document_type=version.document_type,
            language=text.language,
            version=version.version,
            status=version.status,
            title=text.title,
            summary=text.summary,
            body=text.body,
            announced_at=version.announced_at,
            effective_at=version.effective_at,
            superseded_at=version.superseded_at,
            requires_reconsent=version.requires_reconsent,
            is_authoritative=text.is_authoritative,
            translations=tuple(
                TranslationRecord(other.language, other.id, other.is_authoritative)
                for other in others
            ),
        )

    async def list_versions(
        self,
        *,
        document_type: str | None,
        language: str,
        language_filter: bool,
        status: str | None,
        sort_key: str,
        sorting_method: SortingMethod,
        offset: int,
        limit: int,
    ) -> tuple[list[DocumentSummaryRecord], int]:
        version = LegalDocumentVersionModel
        conditions: list[ColumnElement[bool]] = [
            version.status.in_(PUBLIC_STATUSES),
            version.effective_at.is_not(None),
        ]
        if document_type is not None:
            conditions.append(version.document_type == document_type)
        if status is not None:
            conditions.append(version.status == status)
        if language_filter:
            conditions.append(
                select(LegalDocumentTextModel.id)
                .where(
                    LegalDocumentTextModel.version_id == version.id,
                    LegalDocumentTextModel.language == language,
                )
                .exists()
            )
        total = await self._session.scalar(
            select(func.count()).select_from(version).where(*conditions)
        )
        number = (
            cast(func.split_part(version.version, ".", 1), Integer),
            cast(func.split_part(version.version, ".", 2), Integer),
        )
        columns = {"effective_at": (version.effective_at,), "version": number}[sort_key]
        ordering = [
            column.asc() if sorting_method == SortingMethod.ASC else column.desc()
            for column in columns
        ]
        versions = (
            await self._session.scalars(
                select(version)
                .where(*conditions)
                .order_by(*ordering, version.id)
                .offset(offset)
                .limit(limit)
            )
        ).all()
        texts = await self._texts_for([row.id for row in versions], language)
        items = [
            DocumentSummaryRecord(
                document_id=texts[row.id].id,
                document_type=row.document_type,
                language=texts[row.id].language,
                version=row.version,
                status=row.status,
                title=texts[row.id].title,
                effective_at=row.effective_at,  # type: ignore[arg-type]
                is_authoritative=texts[row.id].is_authoritative,
                upcoming=None,
            )
            for row in versions
            if row.id in texts
        ]
        return items, int(total or 0)


class SqlAlchemyLegalDocumentActivationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_due_types(self, now: datetime) -> list[str]:
        version = LegalDocumentVersionModel
        rows = await self._session.scalars(
            select(version.document_type)
            .where(version.status == "announced", version.effective_at <= now)
            .order_by(version.document_type)
        )
        return list(rows)

    async def lock_type(self, document_type: str) -> list[VersionRow]:
        version = LegalDocumentVersionModel
        rows = await self._session.scalars(
            select(version)
            .where(
                version.document_type == document_type,
                version.status.in_(["effective", "announced"]),
            )
            .order_by(
                cast(func.split_part(version.version, ".", 1), Integer),
                cast(func.split_part(version.version, ".", 2), Integer),
            )
            .with_for_update()
        )
        return [
            VersionRow(
                id=row.id,
                document_type=row.document_type,
                version=row.version,
                status=row.status,
                requires_reconsent=row.requires_reconsent,
                effective_at=row.effective_at,
            )
            for row in rows
        ]

    async def supersede(self, version_id: UUID, at: datetime) -> None:
        await self._session.execute(
            update(LegalDocumentVersionModel)
            .where(LegalDocumentVersionModel.id == version_id)
            .values(status="superseded", superseded_at=at)
        )
        await self._session.flush()

    async def make_effective(self, version_id: UUID) -> None:
        await self._session.execute(
            update(LegalDocumentVersionModel)
            .where(LegalDocumentVersionModel.id == version_id)
            .values(status="effective")
        )
        await self._session.flush()
