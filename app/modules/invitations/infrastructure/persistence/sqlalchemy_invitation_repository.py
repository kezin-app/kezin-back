from collections.abc import Collection, Sequence
from datetime import date, datetime
from uuid import UUID

from sqlalchemy import delete, func, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.invitations.domain.entities import Invitation, InvitationCooldown
from app.modules.invitations.domain.enums import CooldownSource, CooldownStatus, InvitationStatus
from app.modules.invitations.domain.interfaces.repositories import NewInvitation
from app.modules.invitations.infrastructure.persistence.sqlalchemy_models import (
    InvitationCooldownModel,
    InvitationModel,
)


class SqlAlchemyInvitationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_invited_recipient_ids(
        self, *, event_id: UUID, sender_id: UUID, recipient_ids: Collection[UUID]
    ) -> frozenset[UUID]:
        if not recipient_ids:
            return frozenset()
        rows = await self._session.execute(
            select(InvitationModel.recipient_id).where(
                InvitationModel.event_id == event_id,
                InvitationModel.sender_id == sender_id,
                InvitationModel.recipient_id.in_(recipient_ids),
            )
        )
        return frozenset(rows.scalars())

    async def has_active_invitation(self, event_id: UUID, user_id: UUID) -> bool:
        found = await self._session.execute(
            select(InvitationModel.id)
            .where(
                InvitationModel.event_id == event_id,
                InvitationModel.recipient_id == user_id,
                InvitationModel.status == InvitationStatus.SENT.value,
                InvitationModel.delivered.is_(True),
            )
            .limit(1)
        )
        return found.first() is not None

    async def get(self, invitation_id: UUID) -> Invitation | None:
        model = await self._session.get(InvitationModel, invitation_id)
        return None if model is None else invitation_from_model(model)

    async def mark_reported(
        self, invitation_id: UUID, *, case_id: UUID, decided_at: datetime
    ) -> bool:
        result = await self._session.execute(
            update(InvitationModel)
            .where(
                InvitationModel.id == invitation_id,
                InvitationModel.status != InvitationStatus.REPORTED.value,
            )
            .values(
                status=InvitationStatus.REPORTED.value,
                report_case_id=case_id,
                decided_at=decided_at,
            )
        )
        return result.rowcount > 0  # type: ignore[attr-defined]

    async def count_sent(self, sender_id: UUID, *, since: datetime | None) -> int:
        statement = select(func.count()).where(InvitationModel.sender_id == sender_id)
        if since is not None:
            statement = statement.where(InvitationModel.created_at >= since)
        return (await self._session.execute(statement)).scalar_one()

    async def count_reported(self, sender_id: UUID, *, since: datetime) -> int:
        return (
            await self._session.execute(
                select(func.count()).where(
                    InvitationModel.sender_id == sender_id,
                    InvitationModel.status == InvitationStatus.REPORTED.value,
                    InvitationModel.decided_at >= since,
                )
            )
        ).scalar_one()

    async def delete_of_user(self, user_id: UUID, *, except_ids: Collection[UUID]) -> int:
        statement = delete(InvitationModel).where(
            or_(InvitationModel.sender_id == user_id, InvitationModel.recipient_id == user_id)
        )
        if except_ids:
            statement = statement.where(InvitationModel.id.not_in(except_ids))
        return (await self._session.execute(statement)).rowcount  # type: ignore[attr-defined]

    async def delete_by_ids(self, invitation_ids: Collection[UUID]) -> int:
        if not invitation_ids:
            return 0
        result = await self._session.execute(
            delete(InvitationModel).where(InvitationModel.id.in_(invitation_ids))
        )
        return result.rowcount  # type: ignore[attr-defined]

    async def mark_undelivered(self, *, sender_id: UUID, recipient_id: UUID) -> int:
        result = await self._session.execute(
            update(InvitationModel)
            .where(
                InvitationModel.sender_id == sender_id,
                InvitationModel.recipient_id == recipient_id,
                InvitationModel.status == InvitationStatus.SENT.value,
                InvitationModel.delivered.is_(True),
            )
            .values(delivered=False)
        )
        return result.rowcount  # type: ignore[attr-defined]

    async def lock_sender_quota(self, sender_id: UUID) -> None:
        key = (sender_id.int >> 64) - (1 << 63)
        await self._session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": key})

    async def count_sent_on(self, sender_id: UUID, local_date: date) -> int:
        return (
            await self._session.execute(
                select(func.count()).where(
                    InvitationModel.sender_id == sender_id,
                    InvitationModel.sender_local_date == local_date,
                )
            )
        ).scalar_one()

    async def insert_many(self, invitations: Sequence[NewInvitation]) -> Sequence[Invitation]:
        models = [
            InvitationModel(
                event_id=item.event_id,
                sender_id=item.sender_id,
                recipient_id=item.recipient_id,
                delivered=item.delivered,
                sender_local_date=item.sender_local_date,
                created_at=item.created_at,
            )
            for item in invitations
        ]
        self._session.add_all(models)
        await self._session.flush()
        return [invitation_from_model(model) for model in models]

    async def list_active_received(self, recipient_id: UUID) -> Sequence[Invitation]:
        rows = await self._session.execute(
            select(InvitationModel).where(
                InvitationModel.recipient_id == recipient_id,
                InvitationModel.status == InvitationStatus.SENT.value,
                InvitationModel.delivered.is_(True),
            )
        )
        return [invitation_from_model(model) for model in rows.scalars()]

    async def get_received(self, invitation_id: UUID, recipient_id: UUID) -> Invitation | None:
        model = (
            await self._session.execute(
                select(InvitationModel)
                .where(
                    InvitationModel.id == invitation_id,
                    InvitationModel.recipient_id == recipient_id,
                    InvitationModel.delivered.is_(True),
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        return None if model is None else invitation_from_model(model)

    async def mark_declined(self, invitation_id: UUID, decided_at: datetime) -> None:
        await self._session.execute(
            update(InvitationModel)
            .where(InvitationModel.id == invitation_id)
            .values(status=InvitationStatus.DECLINED.value, decided_at=decided_at)
        )

    async def accept_sent(self, *, event_id: UUID, recipient_id: UUID, decided_at: datetime) -> int:
        result = await self._session.execute(
            update(InvitationModel)
            .where(
                InvitationModel.event_id == event_id,
                InvitationModel.recipient_id == recipient_id,
                InvitationModel.status == InvitationStatus.SENT.value,
            )
            .values(status=InvitationStatus.ACCEPTED.value, decided_at=decided_at)
        )
        return result.rowcount  # type: ignore[attr-defined]


def invitation_from_model(model: InvitationModel) -> Invitation:
    return Invitation(
        id=model.id,
        event_id=model.event_id,
        sender_id=model.sender_id,
        recipient_id=model.recipient_id,
        status=InvitationStatus(model.status),
        delivered=model.delivered,
        sender_local_date=model.sender_local_date,
        created_at=model.created_at,
        decided_at=model.decided_at,
        report_case_id=model.report_case_id,
    )


class SqlAlchemyInvitationCooldownRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_latest_active(self, user_id: UUID, now: datetime) -> InvitationCooldown | None:
        model = (
            await self._session.execute(
                select(InvitationCooldownModel)
                .where(
                    InvitationCooldownModel.user_id == user_id,
                    InvitationCooldownModel.status == CooldownStatus.ACTIVE.value,
                    InvitationCooldownModel.until > now,
                )
                .order_by(InvitationCooldownModel.until.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        return None if model is None else cooldown_from_model(model)

    async def create_if_absent(
        self,
        *,
        user_id: UUID,
        source: str,
        decision_id: UUID,
        applied_at: datetime,
        until: datetime,
        case_id: UUID | None,
    ) -> InvitationCooldown | None:
        model = (
            await self._session.execute(
                insert(InvitationCooldownModel)
                .values(
                    user_id=user_id,
                    source=source,
                    decision_id=decision_id,
                    applied_at=applied_at,
                    until=until,
                    case_id=case_id,
                )
                .on_conflict_do_nothing(index_elements=["decision_id"])
                .returning(InvitationCooldownModel)
            )
        ).scalar_one_or_none()
        return None if model is None else cooldown_from_model(model)

    async def end_by_decision(
        self, decision_id: UUID, *, lift_reason: str, ended_at: datetime
    ) -> InvitationCooldown | None:
        model = (
            await self._session.execute(
                update(InvitationCooldownModel)
                .where(
                    InvitationCooldownModel.decision_id == decision_id,
                    InvitationCooldownModel.status == CooldownStatus.ACTIVE.value,
                )
                .values(
                    status=CooldownStatus.ENDED.value, lift_reason=lift_reason, ended_at=ended_at
                )
                .returning(InvitationCooldownModel)
            )
        ).scalar_one_or_none()
        return None if model is None else cooldown_from_model(model)


def cooldown_from_model(model: InvitationCooldownModel) -> InvitationCooldown:
    return InvitationCooldown(
        id=model.id,
        user_id=model.user_id,
        status=CooldownStatus(model.status),
        source=CooldownSource(model.source),
        decision_id=model.decision_id,
        applied_at=model.applied_at,
        until=model.until,
        ended_at=model.ended_at,
        lift_reason=model.lift_reason,
        case_id=model.case_id,
    )
