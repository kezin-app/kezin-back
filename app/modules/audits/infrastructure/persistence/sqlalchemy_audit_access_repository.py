from datetime import date

from sqlalchemy import delete, func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.audits.domain.entities import AccessEntryFields
from app.modules.audits.infrastructure.persistence.sqlalchemy_models import AuditAccessEntryModel

PURGE_SETTING = "kezin.audit_purge"


class SqlAlchemyAuditAccessRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, entry: AccessEntryFields) -> None:
        await self._session.execute(
            insert(AuditAccessEntryModel).values(
                id=entry.id,
                occurred_at=entry.occurred_at,
                actor_id=entry.actor_id,
                actor_role=entry.actor_role,
                is_emergency=entry.is_emergency,
                access_kind=entry.access_kind,
                object_type=entry.object_type,
                object_id=entry.object_id,
                reason=entry.reason,
                case_id=entry.case_id,
                details=entry.details,
                purge_after=entry.purge_after,
            )
        )

    async def purge_expired(self, today: date) -> int:
        # `set_config(..., true)` is `SET LOCAL`: the setting that lets the delete trigger pass
        # lasts until the caller's transaction ends, and is cleared again right after the delete.
        await self._session.execute(select(func.set_config(PURGE_SETTING, "on", True)))
        result = await self._session.execute(
            delete(AuditAccessEntryModel)
            .where(AuditAccessEntryModel.purge_after < today)
            .execution_options(synchronize_session=False)
        )
        await self._session.execute(select(func.set_config(PURGE_SETTING, "off", True)))
        return int(result.rowcount)  # type: ignore[attr-defined]
