from collections.abc import Collection
from datetime import datetime
from uuid import UUID

from sqlalchemy import ColumnElement, Select, and_, any_, func, literal, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.notifications.domain.entities import StaffAlertInboxItem
from app.modules.notifications.domain.enums import StaffAlertType
from app.modules.notifications.infrastructure.persistence.sqlalchemy_models import (
    NotificationStaffAlertModel,
    NotificationStaffAlertReadModel,
)

_Alert = NotificationStaffAlertModel
_Read = NotificationStaffAlertReadModel


class SqlAlchemyStaffAlertInboxRepository:
    """The staff alerts one staff member sees and their read rows (story 20-13). Never commits."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_visible(
        self,
        user_id: UUID,
        role: str,
        *,
        alert_types: Collection[StaffAlertType],
        unread_only: bool,
        newest_first: bool,
        offset: int,
        limit: int,
    ) -> tuple[list[StaffAlertInboxItem], int]:
        conditions = _visible(user_id, role, alert_types)
        if unread_only:
            conditions.append(_Read.alert_id.is_(None))
        order = (
            (_Alert.created_at.desc(), _Alert.id.desc())
            if newest_first
            else (_Alert.created_at.asc(), _Alert.id.asc())
        )
        rows = await self._session.execute(
            _with_read(select(_Alert, _Read.read_at), user_id)
            .where(*conditions)
            .order_by(*order)
            .offset(offset)
            .limit(limit)
        )
        total = await self._session.scalar(
            _with_read(select(func.count(_Alert.id)), user_id).where(*conditions)
        )
        return [_item(alert, read_at) for alert, read_at in rows.all()], int(total or 0)

    async def count_unread(
        self, user_id: UUID, role: str, *, alert_types: Collection[StaffAlertType]
    ) -> int:
        total = await self._session.scalar(
            _with_read(select(func.count(_Alert.id)), user_id).where(
                *_visible(user_id, role, alert_types), _Read.alert_id.is_(None)
            )
        )
        return int(total or 0)

    async def get_visible(
        self,
        user_id: UUID,
        role: str,
        alert_id: UUID,
        *,
        alert_types: Collection[StaffAlertType],
    ) -> StaffAlertInboxItem | None:
        row = (
            await self._session.execute(
                _with_read(select(_Alert, _Read.read_at), user_id).where(
                    _Alert.id == alert_id, *_visible(user_id, role, alert_types)
                )
            )
        ).first()
        if row is None:
            return None
        alert, read_at = row
        return _item(alert, read_at)

    async def mark_read(
        self, alert_id: UUID, user_id: UUID, *, now: datetime
    ) -> tuple[datetime, bool]:
        inserted = await self._session.scalar(
            insert(_Read)
            .values(alert_id=alert_id, user_id=user_id, read_at=now)
            .on_conflict_do_nothing(index_elements=[_Read.alert_id, _Read.user_id])
            .returning(_Read.read_at)
        )
        if inserted is not None:
            return inserted, True
        stored = await self._session.scalar(
            select(_Read.read_at).where(_Read.alert_id == alert_id, _Read.user_id == user_id)
        )
        return (stored or now), False


def _with_read[*Ts](statement: Select[*Ts], user_id: UUID) -> Select[*Ts]:
    return statement.select_from(_Alert).outerjoin(
        _Read, and_(_Read.alert_id == _Alert.id, _Read.user_id == user_id)
    )


def _visible(
    user_id: UUID, role: str, alert_types: Collection[StaffAlertType]
) -> list[ColumnElement[bool]]:
    return [
        or_(
            _Alert.recipient_user_id == user_id,
            and_(_Alert.recipient_user_id.is_(None), literal(role) == any_(_Alert.roles)),
        ),
        _Alert.alert_type.in_([alert_type.value for alert_type in alert_types]),
    ]


def _item(alert: NotificationStaffAlertModel, read_at: datetime | None) -> StaffAlertInboxItem:
    return StaffAlertInboxItem(
        id=alert.id,
        alert_type=StaffAlertType(alert.alert_type),
        object_type=alert.object_type,
        object_id=alert.object_id,
        params={str(key): str(value) for key, value in alert.params.items()},
        created_at=alert.created_at,
        read_at=read_at,
    )
