from collections.abc import Sequence
from datetime import datetime
from typing import Any, NoReturn
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.paging import sort_admin_query
from app.common.pagination.schemas import PaginationParams, SortingMethod
from app.modules.reports.domain.entities import (
    StopWordFilter,
    StopWordFingerprint,
    StopWordRecord,
    StopWordTerm,
)
from app.modules.reports.domain.enums import StopWordLanguage, StopWordSeverity
from app.modules.reports.domain.exceptions import AdminReportStopWordDuplicateError
from app.modules.reports.infrastructure.persistence.sqlalchemy_models import StopWordModel

S = StopWordModel
_ACTIVE_TERM_INDEX = "uq_stop_word_active_term"

# `updated_at` sorts by the last change: a term never edited counts from when it was added.
_SORT_COLUMNS: dict[str, Any] = {
    "term": S.normalized_term,
    "added_at": S.added_at,
    "updated_at": func.coalesce(S.updated_at, S.added_at),
}


class SqlAlchemyStopWordRepository:
    """The stop-word list: the screening read side and the admin list and edits, in the
    caller's transaction."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_active(self) -> Sequence[StopWordTerm]:
        rows = await self._session.execute(
            select(S).where(S.archived_at.is_(None)).order_by(S.added_at, S.id)
        )
        return [
            StopWordTerm(
                id=row.id,
                term=row.term,
                normalized_term=row.normalized_term,
                language=row.language,
                severity=row.severity,
            )
            for row in rows.scalars()
        ]

    async def fingerprint(self) -> StopWordFingerprint:
        changed = func.max(
            func.greatest(
                S.added_at,
                func.coalesce(S.updated_at, S.added_at),
                func.coalesce(S.archived_at, S.added_at),
            )
        )
        row = (
            await self._session.execute(
                select(
                    func.count(),
                    func.count().filter(S.archived_at.is_(None)),
                    changed,
                )
            )
        ).one()
        return StopWordFingerprint(rows=row[0], active=row[1], changed_at=row[2])

    async def list_page(
        self,
        word_filter: StopWordFilter,
        *,
        offset: int,
        limit: int,
        sort_key: str,
        sorting_method: SortingMethod,
    ) -> tuple[Sequence[StopWordRecord], int]:
        conditions: list[Any] = [
            S.archived_at.is_not(None) if word_filter.archived else S.archived_at.is_(None)
        ]
        if word_filter.query is not None:
            conditions.append(S.normalized_term.contains(word_filter.query, autoescape=True))
        if word_filter.language is not None:
            conditions.append(S.language == word_filter.language.value)
        if word_filter.severity is not None:
            conditions.append(S.severity == word_filter.severity.value)
        base = select(S).where(*conditions)
        params = PaginationParams(
            page_number=offset // limit + 1,
            limit=limit,
            sorting_method=sorting_method,
            sort_key=sort_key,
        )
        ordered = sort_admin_query(base, params, _SORT_COLUMNS, tie_breakers=(S.language, S.id))
        total = (
            await self._session.execute(select(func.count()).select_from(base.subquery()))
        ).scalar_one()
        rows = (await self._session.execute(ordered.offset(offset).limit(limit))).scalars()
        return [_record(row) for row in rows], total

    async def lock(self, stop_word_id: UUID) -> StopWordRecord | None:
        row = (
            await self._session.execute(select(S).where(S.id == stop_word_id).with_for_update())
        ).scalar_one_or_none()
        return None if row is None else _record(row)

    async def has_active_duplicate(
        self, normalized_term: str, language: StopWordLanguage, *, exclude_id: UUID | None
    ) -> bool:
        statement = select(S.id).where(
            S.normalized_term == normalized_term,
            S.language == language.value,
            S.archived_at.is_(None),
        )
        if exclude_id is not None:
            statement = statement.where(S.id != exclude_id)
        return (await self._session.execute(statement.limit(1))).first() is not None

    async def add(
        self,
        *,
        term: str,
        normalized_term: str,
        language: StopWordLanguage,
        severity: StopWordSeverity,
        staff_id: UUID,
        now: datetime,
    ) -> StopWordRecord:
        row = S(
            term=term,
            normalized_term=normalized_term,
            language=language.value,
            severity=severity.value,
            added_by_staff_id=staff_id,
            added_at=now,
        )
        try:
            async with self._session.begin_nested():
                self._session.add(row)
                await self._session.flush()
        except IntegrityError as error:
            _raise_duplicate_or_reraise(error)
        return _record(row)

    async def update(
        self,
        stop_word_id: UUID,
        *,
        term: str,
        normalized_term: str,
        severity: StopWordSeverity,
        staff_id: UUID,
        now: datetime,
    ) -> StopWordRecord:
        row = await self._row(stop_word_id)
        try:
            async with self._session.begin_nested():
                row.term = term
                row.normalized_term = normalized_term
                row.severity = severity.value
                row.updated_by_staff_id = staff_id
                row.updated_at = now
                await self._session.flush()
        except IntegrityError as error:
            _raise_duplicate_or_reraise(error)
        return _record(row)

    async def archive(self, stop_word_id: UUID, *, staff_id: UUID, now: datetime) -> StopWordRecord:
        row = await self._row(stop_word_id)
        row.archived_at = now
        row.updated_by_staff_id = staff_id
        row.updated_at = now
        await self._session.flush()
        return _record(row)

    async def _row(self, stop_word_id: UUID) -> StopWordModel:
        row = await self._session.get(S, stop_word_id)
        if row is None:
            raise LookupError(stop_word_id)
        return row


def _raise_duplicate_or_reraise(error: IntegrityError) -> NoReturn:
    """The active-term unique index means a concurrent twin; any other violation is a bug."""
    # asyncpg's `UniqueViolationError` is the cause of the DBAPI wrapper SQLAlchemy raises.
    driver_error = getattr(error.orig, "__cause__", None)
    if getattr(driver_error, "constraint_name", None) == _ACTIVE_TERM_INDEX:
        raise AdminReportStopWordDuplicateError() from error
    raise error


def _record(row: StopWordModel) -> StopWordRecord:
    return StopWordRecord(
        id=row.id,
        term=row.term,
        normalized_term=row.normalized_term,
        language=StopWordLanguage(row.language),
        severity=StopWordSeverity(row.severity),
        added_by_staff_id=row.added_by_staff_id,
        added_at=row.added_at,
        updated_by_staff_id=row.updated_by_staff_id,
        updated_at=row.updated_at,
        archived_at=row.archived_at,
    )
