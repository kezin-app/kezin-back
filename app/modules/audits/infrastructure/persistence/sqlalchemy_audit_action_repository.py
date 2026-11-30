from sqlalchemy import func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.audits.domain.entities import ActionEntryFields
from app.modules.audits.domain.rules.entry_hash import CHAIN_LOCK_NAME
from app.modules.audits.infrastructure.persistence.sqlalchemy_models import AuditActionEntryModel


class SqlAlchemyAuditActionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def lock_chain(self) -> None:
        await self._session.execute(
            select(func.pg_advisory_xact_lock(func.hashtext(CHAIN_LOCK_NAME)))
        )

    async def latest_entry_hash(self) -> str | None:
        statement = (
            select(AuditActionEntryModel.entry_hash)
            .order_by(AuditActionEntryModel.seq.desc())
            .limit(1)
        )
        return await self._session.scalar(statement)

    async def add(
        self, entry: ActionEntryFields, *, prev_hash: str | None, entry_hash: str
    ) -> None:
        await self._session.execute(
            insert(AuditActionEntryModel).values(
                id=entry.id,
                occurred_at=entry.occurred_at,
                actor_kind=entry.actor_kind,
                actor_id=entry.actor_id,
                actor_role=entry.actor_role,
                session_id=entry.session_id,
                is_emergency=entry.is_emergency,
                action=entry.action,
                module=entry.module,
                object_type=entry.object_type,
                object_id=entry.object_id,
                case_id=entry.case_id,
                rule_code=entry.rule_code,
                reason=entry.reason,
                evidence_ref=entry.evidence_ref,
                authority_order_ref=entry.authority_order_ref,
                details=entry.details,
                request_id=entry.request_id,
                prev_hash=prev_hash,
                entry_hash=entry_hash,
            )
        )
