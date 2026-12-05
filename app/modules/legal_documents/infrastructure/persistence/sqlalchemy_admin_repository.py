from collections import defaultdict
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import ColumnElement, Integer, cast, func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.paging import page_admin_query
from app.common.pagination.schemas import PaginationParams, SortingMethod
from app.modules.legal_documents.domain.entities import (
    AdminTextRecord,
    AdminVersionDetailRecord,
    AdminVersionRecord,
)
from app.modules.legal_documents.infrastructure.persistence.sqlalchemy_models import (
    LegalDocumentTextModel,
    LegalDocumentVersionModel,
)

_LANGUAGE_ORDER = {"kk": 0, "ru": 1, "en": 2}


class SqlAlchemyLegalDocumentAdminRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_versions(
        self, *, document_type: str | None, status: str | None, params: PaginationParams
    ) -> tuple[list[AdminVersionRecord], int]:
        version = LegalDocumentVersionModel
        conditions: list[ColumnElement[bool]] = []
        if document_type is not None:
            conditions.append(version.document_type == document_type)
        if status is not None:
            conditions.append(version.status == status)
        columns = {"created_at": version.created_at, "effective_at": version.effective_at}
        column = columns[params.sort_key]  # the use case has checked the key
        direction = column.desc() if params.sorting_method == SortingMethod.DESC else column.asc()
        # Drafts have no effective_at; they sort last in both directions.
        statement = select(version).where(*conditions).order_by(direction.nulls_last(), version.id)
        total = await self._session.scalar(
            select(func.count()).select_from(version).where(*conditions)
        )
        rows = (await self._session.scalars(page_admin_query(statement, params))).all()
        languages = await self._languages_of([row.id for row in rows])
        return [_record(row, languages.get(row.id, ())) for row in rows], int(total or 0)

    async def get_version(self, version_id: UUID) -> AdminVersionDetailRecord | None:
        row = await self._session.get(LegalDocumentVersionModel, version_id, populate_existing=True)
        if row is None:
            return None
        texts = sorted(
            (
                await self._session.scalars(
                    select(LegalDocumentTextModel)
                    .where(LegalDocumentTextModel.version_id == version_id)
                    .execution_options(populate_existing=True)
                )
            ).all(),
            key=lambda item: _LANGUAGE_ORDER[item.language],
        )
        return AdminVersionDetailRecord(
            version=_record(row, tuple(item.language for item in texts)),
            texts=tuple(
                AdminTextRecord(
                    document_id=item.id,
                    language=item.language,
                    title=item.title,
                    summary=item.summary,
                    body=item.body,
                    is_authoritative=item.is_authoritative,
                    updated_at=item.updated_at,
                )
                for item in texts
            ),
        )

    async def lock_document_type(self, document_type: str) -> None:
        await self._session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
            {"key": f"legal_documents:type:{document_type}"},
        )

    async def list_version_numbers(self, document_type: str) -> list[str]:
        rows = await self._session.scalars(
            select(LegalDocumentVersionModel.version).where(
                LegalDocumentVersionModel.document_type == document_type
            )
        )
        return list(rows)

    async def insert_draft(
        self,
        *,
        document_type: str,
        version: str,
        requires_reconsent: bool,
        created_by: UUID,
        created_at: datetime,
    ) -> UUID:
        row = LegalDocumentVersionModel(
            document_type=document_type,
            version=version,
            status="draft",
            requires_reconsent=requires_reconsent,
            created_by=created_by,
            created_at=created_at,
        )
        self._session.add(row)
        await self._session.flush()
        return row.id

    async def lock_version(self, version_id: UUID) -> AdminVersionRecord | None:
        row = await self._session.scalar(
            select(LegalDocumentVersionModel)
            .where(LegalDocumentVersionModel.id == version_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if row is None:
            return None
        languages = await self._languages_of([version_id])
        return _record(row, languages.get(version_id, ()))

    async def upsert_text(
        self,
        version_id: UUID,
        *,
        language: str,
        title: str,
        summary: str,
        body: str,
        updated_at: datetime,
    ) -> None:
        statement = insert(LegalDocumentTextModel).values(
            id=uuid4(),
            version_id=version_id,
            language=language,
            title=title,
            summary=summary,
            body=body,
            updated_at=updated_at,
        )
        await self._session.execute(
            statement.on_conflict_do_update(
                constraint="uq_legal_document_texts_version_language",
                set_={
                    "title": statement.excluded.title,
                    "summary": statement.excluded.summary,
                    "body": statement.excluded.body,
                    "updated_at": statement.excluded.updated_at,
                },
            )
        )
        await self._session.flush()

    async def lock_live_versions(self, document_type: str) -> list[tuple[str, str]]:
        version = LegalDocumentVersionModel
        rows = await self._session.execute(
            select(version.status, version.version)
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
        return [(status, number) for status, number in rows]

    async def announce(
        self,
        version_id: UUID,
        *,
        announced_at: datetime,
        announced_by: UUID,
        effective_at: datetime,
        requires_reconsent: bool,
    ) -> None:
        await self._session.execute(
            update(LegalDocumentVersionModel)
            .where(LegalDocumentVersionModel.id == version_id)
            .values(
                status="announced",
                announced_at=announced_at,
                announced_by=announced_by,
                effective_at=effective_at,
                requires_reconsent=requires_reconsent,
            )
        )
        await self._session.flush()

    async def publish(self, version_id: UUID, *, effective_at: datetime) -> None:
        await self._session.execute(
            update(LegalDocumentVersionModel)
            .where(LegalDocumentVersionModel.id == version_id)
            .values(status="effective", effective_at=effective_at)
        )
        await self._session.flush()

    async def _languages_of(self, version_ids: list[UUID]) -> dict[UUID, tuple[str, ...]]:
        if not version_ids:
            return {}
        rows = await self._session.execute(
            select(LegalDocumentTextModel.version_id, LegalDocumentTextModel.language).where(
                LegalDocumentTextModel.version_id.in_(version_ids)
            )
        )
        found: dict[UUID, list[str]] = defaultdict(list)
        for version_id, language in rows:
            found[version_id].append(language)
        return {
            key: tuple(sorted(value, key=_LANGUAGE_ORDER.__getitem__))
            for key, value in found.items()
        }


def _record(row: LegalDocumentVersionModel, languages: tuple[str, ...]) -> AdminVersionRecord:
    return AdminVersionRecord(
        id=row.id,
        document_type=row.document_type,
        version=row.version,
        status=row.status,
        requires_reconsent=row.requires_reconsent,
        languages=languages,
        announced_at=row.announced_at,
        effective_at=row.effective_at,
        superseded_at=row.superseded_at,
        created_at=row.created_at,
    )
