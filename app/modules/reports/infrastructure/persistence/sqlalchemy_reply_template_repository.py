from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.paging import sort_admin_query
from app.common.pagination.schemas import PaginationParams, SortingMethod
from app.modules.reports.domain.entities import ReplyTemplateRecord
from app.modules.reports.domain.enums import ReplyTemplatePurpose
from app.modules.reports.infrastructure.persistence.sqlalchemy_models import (
    ReportReplyTemplateModel,
)

_PURPOSE_ORDER = (
    ReplyTemplatePurpose.REPORT_REPLY,
    ReplyTemplatePurpose.GUEST_REPLY,
    ReplyTemplatePurpose.APPEAL_DECISION,
    ReplyTemplatePurpose.INVITATION_FILE,
)


class SqlAlchemyReplyTemplateRepository:
    """Read side of `admin_reports_list_reply_templates`."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_active(
        self,
        purposes: Sequence[ReplyTemplatePurpose],
        *,
        offset: int,
        limit: int,
        sort_key: str,
        sorting_method: SortingMethod,
    ) -> tuple[Sequence[ReplyTemplateRecord], int]:
        model = ReportReplyTemplateModel
        latest = (
            select(model.code, func.max(model.version).label("version"))
            .where(model.is_active.is_(True))
            .group_by(model.code)
            .subquery()
        )
        conditions: list[Any] = []
        if purposes:
            conditions.append(model.purpose.in_([purpose.value for purpose in purposes]))
        base = (
            select(model)
            .join(latest, (latest.c.code == model.code) & (latest.c.version == model.version))
            .where(*conditions)
        )
        total = (
            await self._session.execute(select(func.count()).select_from(base.subquery()))
        ).scalar_one()
        position = case(
            {purpose.value: index for index, purpose in enumerate(_PURPOSE_ORDER)},
            value=model.purpose,
            else_=len(_PURPOSE_ORDER),
        )
        params = PaginationParams(
            page_number=offset // limit + 1,
            limit=limit,
            sorting_method=sorting_method,
            sort_key=sort_key,
        )
        ordered = sort_admin_query(
            base, params, {"position": position}, tie_breakers=(model.outcome, model.code)
        )
        rows = (await self._session.execute(ordered.offset(offset).limit(limit))).scalars()
        return [_record(row) for row in rows], total

    async def get_active(self, template_id: UUID) -> ReplyTemplateRecord | None:
        row = (
            await self._session.execute(
                select(ReportReplyTemplateModel).where(
                    ReportReplyTemplateModel.id == template_id,
                    ReportReplyTemplateModel.is_active.is_(True),
                )
            )
        ).scalar_one_or_none()
        return None if row is None else _record(row)


def _record(row: ReportReplyTemplateModel) -> ReplyTemplateRecord:
    return ReplyTemplateRecord(
        id=row.id,
        code=row.code,
        purpose=ReplyTemplatePurpose(row.purpose),
        outcome=row.outcome,
        texts=row.texts,
    )
