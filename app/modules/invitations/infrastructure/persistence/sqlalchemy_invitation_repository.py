from collections.abc import Collection, Sequence
from datetime import date, datetime
from uuid import UUID

from sqlalchemy import func, select, text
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
        if model is None:
            return None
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
