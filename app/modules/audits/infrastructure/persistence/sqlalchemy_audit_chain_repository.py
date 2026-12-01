from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.audits.domain.entities import ActionEntryFields, StoredActionEntry
from app.modules.audits.infrastructure.persistence.sqlalchemy_models import AuditActionEntryModel


class SqlAlchemyAuditChainRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def entries_in_window(
        self, start: datetime, end: datetime, *, after_seq: int, limit: int
    ) -> list[StoredActionEntry]:
        statement = (
            select(AuditActionEntryModel)
            .where(
                AuditActionEntryModel.occurred_at >= start,
                AuditActionEntryModel.occurred_at < end,
                AuditActionEntryModel.seq > after_seq,
            )
            .order_by(AuditActionEntryModel.seq)
            .limit(limit)
        )
        return [_stored(row) for row in await self._session.scalars(statement)]

    async def entry_before(self, seq: int) -> StoredActionEntry | None:
        statement = (
            select(AuditActionEntryModel)
            .where(AuditActionEntryModel.seq < seq)
            .order_by(AuditActionEntryModel.seq.desc())
            .limit(1)
        )
        row = await self._session.scalar(statement)
        return None if row is None else _stored(row)


def _stored(row: AuditActionEntryModel) -> StoredActionEntry:
    return StoredActionEntry(
        fields=ActionEntryFields(
            id=row.id,
            occurred_at=row.occurred_at,
            actor_kind=row.actor_kind,
            actor_id=row.actor_id,
            actor_role=row.actor_role,
            session_id=row.session_id,
            is_emergency=row.is_emergency,
            action=row.action,
            module=row.module,
            object_type=row.object_type,
            object_id=row.object_id,
            case_id=row.case_id,
            rule_code=row.rule_code,
            reason=row.reason,
            evidence_ref=row.evidence_ref,
            authority_order_ref=row.authority_order_ref,
            details=row.details,
            request_id=row.request_id,
        ),
        seq=row.seq,
        prev_hash=row.prev_hash,
        entry_hash=row.entry_hash,
    )
