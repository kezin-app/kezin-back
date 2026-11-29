from collections.abc import Collection, Mapping, Sequence
from datetime import datetime
from typing import Any, cast
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    DateTime,
    String,
    Uuid,
    exists,
    literal,
    select,
    tuple_,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB, distinct_on, insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.common.contracts.legal_documents import LegalDocumentType
from app.modules.users.domain.entities import (
    Acknowledgment,
    ConsentRecord,
    DocumentVersion,
    NewAcknowledgment,
    NewConsentRecord,
)
from app.modules.users.domain.enums import (
    AcknowledgmentType,
    ConsentMethod,
    ConsentType,
    UserRole,
    UserStatus,
)
from app.modules.users.domain.interfaces.repositories import (
    ConsentRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import (
    UserAcknowledgmentModel,
    UserConsentRecordModel,
    UserModel,
)


def _documents_json(documents: Sequence[DocumentVersion]) -> list[dict[str, Any]]:
    return [
        {"document_type": document.document_type, "version": document.version}
        for document in documents
    ]


def _documents_entity(documents: Sequence[Mapping[str, Any]]) -> tuple[DocumentVersion, ...]:
    return tuple(
        DocumentVersion(
            document_type=cast(LegalDocumentType, item["document_type"]),
            version=str(item["version"]),
        )
        for item in documents
    )


def _consent_record_entity(model: UserConsentRecordModel) -> ConsentRecord:
    return ConsentRecord(
        id=model.id,
        user_id=model.user_id,
        consent_type=ConsentType(model.consent_type),
        granted=model.granted,
        documents=_documents_entity(model.documents),
        method=ConsentMethod(model.method),
        recorded_at=model.recorded_at,
        reset_notice_seen_at=model.reset_notice_seen_at,
    )


def _acknowledgment_entity(model: UserAcknowledgmentModel) -> Acknowledgment:
    return Acknowledgment(
        type=AcknowledgmentType(model.type),
        documents=_documents_entity(model.documents),
        accepted_at=model.accepted_at,
    )


_NOT_LEAVING = (
    UserModel.status.not_in((UserStatus.DELETION_REQUESTED.value, UserStatus.DELETED.value)),
    UserModel.deleted_at.is_(None),
)


def _latest_c5_records(*conditions: Any) -> Any:
    """The latest C5 row of each user (`DISTINCT ON user_id`), as an aliased entity."""
    latest = (
        select(UserConsentRecordModel)
        .where(UserConsentRecordModel.consent_type == ConsentType.C5.value, *conditions)
        .ext(distinct_on(UserConsentRecordModel.user_id))
        .order_by(
            UserConsentRecordModel.user_id,
            UserConsentRecordModel.recorded_at.desc(),
            UserConsentRecordModel.id.desc(),
        )
        .subquery("latest_c5")
    )
    return aliased(UserConsentRecordModel, latest)


class SqlAlchemyConsentRepository(ConsentRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_latest_consent_records(
        self, user_id: UUID
    ) -> Mapping[ConsentType, ConsentRecord]:
        result = await self._session.execute(
            select(UserConsentRecordModel)
            .where(UserConsentRecordModel.user_id == user_id)
            .ext(distinct_on(UserConsentRecordModel.consent_type))
            .order_by(
                UserConsentRecordModel.consent_type,
                UserConsentRecordModel.recorded_at.desc(),
                UserConsentRecordModel.id.desc(),
            )
        )
        records = (_consent_record_entity(model) for model in result.scalars())
        return {record.consent_type: record for record in records}

    async def insert_consent_record(
        self, user_id: UUID, record: NewConsentRecord, now: datetime
    ) -> ConsentRecord:
        result = await self._session.execute(
            insert(UserConsentRecordModel)
            .values(
                id=uuid4(),
                user_id=user_id,
                consent_type=record.consent_type.value,
                granted=record.granted,
                documents=_documents_json(record.documents),
                method=record.method.value,
                recorded_at=now,
            )
            .returning(UserConsentRecordModel)
        )
        return _consent_record_entity(result.scalar_one())

    async def insert_consent_record_if_latest(
        self, latest: ConsentRecord, record: NewConsentRecord, now: datetime
    ) -> ConsentRecord | None:
        newer = aliased(UserConsentRecordModel)
        newer_exists = exists().where(
            newer.user_id == latest.user_id,
            newer.consent_type == latest.consent_type.value,
            tuple_(newer.recorded_at, newer.id) > tuple_(latest.recorded_at, latest.id),
        )
        columns = [
            UserConsentRecordModel.id,
            UserConsentRecordModel.user_id,
            UserConsentRecordModel.consent_type,
            UserConsentRecordModel.granted,
            UserConsentRecordModel.documents,
            UserConsentRecordModel.method,
            UserConsentRecordModel.recorded_at,
        ]
        values = select(
            literal(uuid4(), Uuid(as_uuid=True)),
            literal(latest.user_id, Uuid(as_uuid=True)),
            literal(record.consent_type.value, String),
            literal(record.granted, Boolean),
            literal(_documents_json(record.documents), JSONB),
            literal(record.method.value, String),
            literal(now, DateTime(timezone=True)),
        ).where(~newer_exists)
        result = await self._session.execute(
            insert(UserConsentRecordModel)
            .from_select(columns, values)
            .returning(UserConsentRecordModel)
        )
        model = result.scalar_one_or_none()
        return None if model is None else _consent_record_entity(model)

    async def mark_reset_notice_seen(self, record_id: UUID, now: datetime) -> None:
        await self._session.execute(
            update(UserConsentRecordModel)
            .where(
                UserConsentRecordModel.id == record_id,
                UserConsentRecordModel.consent_type == ConsentType.C5.value,
                UserConsentRecordModel.method == ConsentMethod.TEXT_CHANGED.value,
                UserConsentRecordModel.reset_notice_seen_at.is_(None),
            )
            .values(reset_notice_seen_at=now)
            .execution_options(synchronize_session=False)
        )

    async def list_latest_granted_c5_records(
        self, after_user_id: UUID | None, limit: int
    ) -> Sequence[ConsentRecord]:
        conditions = (
            () if after_user_id is None else (UserConsentRecordModel.user_id > after_user_id,)
        )
        latest = _latest_c5_records(*conditions)
        result = await self._session.execute(
            select(latest)
            .join(UserModel, UserModel.id == latest.user_id)
            .where(latest.granted.is_(True), *_NOT_LEAVING)
            .order_by(latest.user_id)
            .limit(limit)
        )
        return [_consent_record_entity(model) for model in result.scalars()]

    async def get_marketing_consents(self, user_ids: Collection[UUID]) -> Mapping[UUID, bool]:
        requested = set(user_ids)
        if not requested:
            return {}
        latest = _latest_c5_records(UserConsentRecordModel.user_id.in_(requested))
        result = await self._session.execute(
            select(latest.user_id, latest.granted)
            .join(UserModel, UserModel.id == latest.user_id)
            .where(*_NOT_LEAVING)
        )
        granted = {row.user_id for row in result if row.granted}
        return {user_id: user_id in granted for user_id in requested}

    async def list_marketing_consenting_user_ids(self, offset: int, limit: int) -> Sequence[UUID]:
        latest = _latest_c5_records()
        result = await self._session.execute(
            select(UserModel.id)
            .join(latest, latest.user_id == UserModel.id)
            .where(
                latest.granted.is_(True),
                UserModel.role == UserRole.USER.value,
                UserModel.status == UserStatus.ACTIVE.value,
            )
            .order_by(UserModel.id)
            .offset(offset)
            .limit(limit)
        )
        return list(result.scalars())

    async def get_latest_acknowledgments(
        self, user_id: UUID
    ) -> Mapping[AcknowledgmentType, Acknowledgment]:
        result = await self._session.execute(
            select(UserAcknowledgmentModel)
            .where(UserAcknowledgmentModel.user_id == user_id)
            .order_by(UserAcknowledgmentModel.accepted_at.desc(), UserAcknowledgmentModel.id.desc())
        )
        latest: dict[AcknowledgmentType, Acknowledgment] = {}
        for model in result.scalars():
            acknowledgment = _acknowledgment_entity(model)
            latest.setdefault(acknowledgment.type, acknowledgment)
        return latest

    async def list_consent_records(self, user_id: UUID) -> Sequence[ConsentRecord]:
        result = await self._session.execute(
            select(UserConsentRecordModel)
            .where(UserConsentRecordModel.user_id == user_id)
            .order_by(UserConsentRecordModel.recorded_at, UserConsentRecordModel.id)
        )
        return [_consent_record_entity(model) for model in result.scalars()]

    async def list_acknowledgments(self, user_id: UUID) -> Sequence[Acknowledgment]:
        result = await self._session.execute(
            select(UserAcknowledgmentModel)
            .where(UserAcknowledgmentModel.user_id == user_id)
            .order_by(UserAcknowledgmentModel.accepted_at, UserAcknowledgmentModel.id)
        )
        return [_acknowledgment_entity(model) for model in result.scalars()]

    async def insert_or_get_acknowledgment(
        self, user_id: UUID, acknowledgment: NewAcknowledgment, now: datetime
    ) -> Acknowledgment:
        inserted = await self._session.execute(
            insert(UserAcknowledgmentModel)
            .values(
                id=uuid4(),
                user_id=user_id,
                type=acknowledgment.type.value,
                documents=_documents_json(acknowledgment.documents),
                documents_key=acknowledgment.documents_key,
                accepted_at=now,
            )
            .on_conflict_do_nothing(constraint="uq_user_acknowledgments_version")
            .returning(UserAcknowledgmentModel)
        )
        model = inserted.scalar_one_or_none()
        if model is None:
            stored = await self._session.execute(
                select(UserAcknowledgmentModel).where(
                    UserAcknowledgmentModel.user_id == user_id,
                    UserAcknowledgmentModel.type == acknowledgment.type.value,
                    UserAcknowledgmentModel.documents_key == acknowledgment.documents_key,
                )
            )
            model = stored.scalar_one()
        return _acknowledgment_entity(model)
