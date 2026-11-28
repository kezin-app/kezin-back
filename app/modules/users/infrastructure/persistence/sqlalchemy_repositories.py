from collections.abc import Collection, Mapping, Sequence
from datetime import date, datetime
from typing import Any, cast
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    DateTime,
    String,
    Uuid,
    delete,
    exists,
    func,
    literal,
    null,
    or_,
    select,
    tuple_,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB, distinct_on, insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.common.contracts.legal_documents import LegalDocumentType
from app.modules.users.domain.entities import (
    AccountDeletion,
    AccountHold,
    AccountSettings,
    Acknowledgment,
    AgeReview,
    AppAccount,
    AppProfile,
    CommercialChange,
    ConsentRecord,
    DataExport,
    DataExportFile,
    DerivedAccountStatus,
    DocumentVersion,
    ExportedAccount,
    HeldScope,
    HoldRelease,
    IdentityFlag,
    LegalHold,
    LockedAccount,
    NewAccountDeletion,
    NewAccountHold,
    NewAcknowledgment,
    NewAppUser,
    NewConsentRecord,
    NewDataExport,
    NewIdentityFlag,
    Person,
    ProfileChange,
    SettingsChange,
)
from app.modules.users.domain.enums import (
    AccountHoldKind,
    AccountHoldSource,
    AcknowledgmentType,
    AgeReviewStatus,
    CommercialSetBy,
    ConsentMethod,
    ConsentType,
    DataExportSource,
    DataExportStatus,
    DeletionReason,
    DeletionSource,
    DeletionStatus,
    FeedMode,
    Gender,
    HoldReleaseCause,
    IdentityFlagReason,
    InterfaceLanguage,
    Language,
    SpokenLanguage,
    UserRole,
    UserStatus,
)
from app.modules.users.domain.interfaces.repositories import (
    AccountDeletionRepository,
    AccountHoldRepository,
    AccountRepository,
    ConsentRepository,
    DataExportRepository,
    IdentityFlagRepository,
    PeopleRepository,
    RegistrationRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import (
    UserAccountHoldModel,
    UserAcknowledgmentModel,
    UserAgeReviewModel,
    UserConsentRecordModel,
    UserDataExportModel,
    UserDeletionModel,
    UserIdentityFlagModel,
    UserLegalHoldModel,
    UserModel,
)

_RELEASABLE_KINDS = (AccountHoldKind.SUSPENSION.value, AccountHoldKind.BAN.value)


def _hold_entity(model: UserAccountHoldModel) -> AccountHold:
    return AccountHold(
        hold_id=model.hold_id,
        user_id=model.user_id,
        kind=AccountHoldKind(model.kind),
        source=AccountHoldSource(model.source),
        source_ref=model.source_ref,
        reason_code=model.reason_code,
        case_id=model.case_id,
        starts_at=model.starts_at,
        ends_at=model.ends_at,
        created_at=model.created_at,
        released_at=model.released_at,
        release_cause=(
            HoldReleaseCause(model.release_cause) if model.release_cause is not None else None
        ),
    )


def _locked_account(model: UserModel) -> LockedAccount:
    return LockedAccount(
        user_id=model.id,
        role=UserRole(model.role),
        derived=DerivedAccountStatus(
            status=UserStatus(model.status),
            status_until=model.status_until,
            status_reason_code=model.status_reason_code,
            status_case_id=model.status_case_id,
        ),
        authorization_version=model.authorization_version,
        deleted_at=model.deleted_at,
    )


class SqlAlchemyAccountHoldRepository(AccountHoldRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def lock_accounts(self, user_ids: Collection[UUID]) -> Mapping[UUID, LockedAccount]:
        if not user_ids:
            return {}
        result = await self._session.execute(
            select(UserModel)
            .where(UserModel.id.in_(set(user_ids)))
            .order_by(UserModel.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return {row.id: _locked_account(row) for row in result.scalars()}

    async def insert_hold(
        self, user_id: UUID, hold: NewAccountHold, now: datetime
    ) -> AccountHold | None:
        result = await self._session.execute(
            insert(UserAccountHoldModel)
            .values(
                hold_id=uuid4(),
                user_id=user_id,
                kind=hold.kind.value,
                source=hold.source.value,
                source_ref=hold.source_ref,
                reason_code=hold.reason_code,
                case_id=hold.case_id,
                starts_at=hold.starts_at,
                ends_at=hold.ends_at,
                created_at=now,
            )
            .on_conflict_do_nothing()
            .returning(UserAccountHoldModel)
        )
        row = result.scalar_one_or_none()
        return _hold_entity(row) if row is not None else None

    async def release_hold(
        self, user_id: UUID, release: HoldRelease, now: datetime
    ) -> AccountHold | None:
        result = await self._session.execute(
            update(UserAccountHoldModel)
            .where(
                UserAccountHoldModel.user_id == user_id,
                UserAccountHoldModel.source_ref == release.source_ref,
                UserAccountHoldModel.kind.in_(_RELEASABLE_KINDS),
                UserAccountHoldModel.released_at.is_(None),
            )
            .values(released_at=now, release_cause=release.release_cause.value)
            .returning(UserAccountHoldModel)
        )
        row = result.scalars().first()
        return _hold_entity(row) if row is not None else None

    async def list_active_holds(self, user_id: UUID, now: datetime) -> Sequence[AccountHold]:
        result = await self._session.execute(
            select(UserAccountHoldModel)
            .where(
                UserAccountHoldModel.user_id == user_id,
                UserAccountHoldModel.released_at.is_(None),
                or_(UserAccountHoldModel.ends_at.is_(None), UserAccountHoldModel.ends_at > now),
            )
            .order_by(UserAccountHoldModel.created_at, UserAccountHoldModel.hold_id)
        )
        return [_hold_entity(row) for row in result.scalars()]

    async def write_derived_status(
        self, user_id: UUID, derived: DerivedAccountStatus, now: datetime
    ) -> int:
        result = await self._session.execute(
            update(UserModel)
            .where(UserModel.id == user_id)
            .values(
                status=derived.status.value,
                status_until=derived.status_until,
                status_reason_code=derived.status_reason_code,
                status_case_id=derived.status_case_id,
                authorization_version=UserModel.authorization_version + 1,
                updated_at=now,
            )
            .returning(UserModel.authorization_version)
        )
        return int(result.scalar_one())


def _deletion_entity(model: UserDeletionModel) -> AccountDeletion:
    return AccountDeletion(
        id=model.id,
        user_id=model.user_id,
        source=DeletionSource(model.source),
        reason=DeletionReason(model.reason),
        requested_at=model.requested_at,
        verified_at=model.verified_at,
        sign_in_blocked_at=model.sign_in_blocked_at,
        due_on=model.due_on,
        status=DeletionStatus(model.status),
    )


def _held_scope_json(scope: HeldScope) -> dict[str, Any]:
    return {
        "hold_id": str(scope.hold_id),
        "module": scope.module,
        "object_type": scope.object_type,
        "object_ids": [str(object_id) for object_id in scope.object_ids],
    }


class SqlAlchemyAccountDeletionRepository(AccountDeletionRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def insert_deletion(
        self, user_id: UUID, deletion: NewAccountDeletion
    ) -> AccountDeletion | None:
        result = await self._session.execute(
            insert(UserDeletionModel)
            .values(
                id=uuid4(),
                user_id=user_id,
                source=deletion.source.value,
                reason=deletion.reason.value,
                requested_at=deletion.requested_at,
                verified_at=deletion.requested_at,
                sign_in_blocked_at=deletion.requested_at,
                due_on=deletion.due_on,
                status=DeletionStatus.SIGN_IN_BLOCKED.value,
            )
            .on_conflict_do_nothing(
                index_elements=[UserDeletionModel.user_id],
                index_where=UserDeletionModel.status != DeletionStatus.COMPLETED.value,
            )
            .returning(UserDeletionModel)
        )
        row = result.scalar_one_or_none()
        return _deletion_entity(row) if row is not None else None

    async def set_deletion_dates(
        self, user_id: UUID, *, requested_at: datetime, due_on: date, now: datetime
    ) -> None:
        await self._session.execute(
            update(UserModel)
            .where(UserModel.id == user_id)
            .values(deletion_requested_at=requested_at, deletion_due_on=due_on, updated_at=now)
        )

    async def list_sign_in_blocked(
        self, *, limit: int, after: AccountDeletion | None = None
    ) -> Sequence[AccountDeletion]:
        statement = select(UserDeletionModel).where(
            UserDeletionModel.status == DeletionStatus.SIGN_IN_BLOCKED.value
        )
        if after is not None:
            statement = statement.where(
                tuple_(UserDeletionModel.due_on, UserDeletionModel.id)
                > tuple_(literal(after.due_on), literal(after.id))
            )
        result = await self._session.execute(
            statement.order_by(UserDeletionModel.due_on, UserDeletionModel.id).limit(limit)
        )
        return [_deletion_entity(row) for row in result.scalars()]

    async def lock_sign_in_blocked(self, deletion_id: UUID) -> AccountDeletion | None:
        result = await self._session.execute(
            select(UserDeletionModel)
            .where(
                UserDeletionModel.id == deletion_id,
                UserDeletionModel.status == DeletionStatus.SIGN_IN_BLOCKED.value,
            )
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        )
        row = result.scalar_one_or_none()
        return _deletion_entity(row) if row is not None else None

    async def list_active_legal_holds(self, user_id: UUID) -> Sequence[LegalHold]:
        result = await self._session.execute(
            select(UserLegalHoldModel)
            .where(
                UserLegalHoldModel.user_id == user_id,
                UserLegalHoldModel.released_at.is_(None),
            )
            .order_by(UserLegalHoldModel.placed_at, UserLegalHoldModel.id)
        )
        return [
            LegalHold(
                id=row.id,
                held_module=row.held_module,
                held_object_type=row.held_object_type,
                held_object_ids=tuple(row.held_object_ids),
            )
            for row in result.scalars()
        ]

    async def set_deleted_at(self, user_id: UUID, deleted_at: datetime) -> None:
        await self._session.execute(
            update(UserModel)
            .where(UserModel.id == user_id)
            .values(deleted_at=deleted_at, updated_at=deleted_at)
        )

    async def clear_personal_fields(self, user_id: UUID, now: datetime) -> None:
        await self._session.execute(
            update(UserModel)
            .where(UserModel.id == user_id)
            .values(
                display_name=None,
                date_of_birth=None,
                gender=None,
                city_id=None,
                interest_ids=[],
                spoken_languages=[],
                avatar_media_id=None,
                cover_media_id=None,
                updated_at=now,
            )
        )

    async def finish_deletion(
        self,
        deletion_id: UUID,
        *,
        status: DeletionStatus,
        held_scopes: Sequence[HeldScope],
        completed_at: datetime | None,
    ) -> None:
        await self._session.execute(
            update(UserDeletionModel)
            .where(UserDeletionModel.id == deletion_id)
            .values(
                status=status.value,
                # An empty list is stored as SQL NULL, not as JSON `null` or `[]`.
                held_scopes=[_held_scope_json(scope) for scope in held_scopes] or null(),
                completed_at=completed_at,
            )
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


async def _latest_acknowledgments(
    session: AsyncSession, user_id: UUID
) -> Mapping[AcknowledgmentType, Acknowledgment]:
    result = await session.execute(
        select(UserAcknowledgmentModel)
        .where(UserAcknowledgmentModel.user_id == user_id)
        .order_by(UserAcknowledgmentModel.accepted_at.desc(), UserAcknowledgmentModel.id.desc())
    )
    latest: dict[AcknowledgmentType, Acknowledgment] = {}
    for model in result.scalars():
        acknowledgment = _acknowledgment_entity(model)
        latest.setdefault(acknowledgment.type, acknowledgment)
    return latest


async def _insert_consent_record(
    session: AsyncSession, user_id: UUID, record: NewConsentRecord, now: datetime
) -> ConsentRecord:
    result = await session.execute(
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


class SqlAlchemyRegistrationRepository(RegistrationRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def insert_app_user(self, user: NewAppUser, now: datetime) -> UUID:
        user_id = uuid4()
        await self._session.execute(
            insert(UserModel).values(
                id=user_id,
                role=UserRole.USER.value,
                display_name=user.display_name,
                date_of_birth=user.date_of_birth,
                city_id=user.city_id,
                interest_ids=list(user.interest_ids),
                interface_language=InterfaceLanguage.SYSTEM.value,
                effective_language=user.effective_language,
                created_at=now,
                updated_at=now,
            )
        )
        return user_id

    async def insert_consent_record(
        self, user_id: UUID, record: NewConsentRecord, now: datetime
    ) -> ConsentRecord:
        return await _insert_consent_record(self._session, user_id, record, now)


def _app_account_entity(model: UserModel) -> AppAccount:
    return AppAccount(
        user_id=model.id,
        status=UserStatus(model.status),
        display_name=model.display_name,
        settings=AccountSettings(
            interface_language=InterfaceLanguage(model.interface_language),
            effective_language=Language(model.effective_language),
            feed_mode=FeedMode(model.feed_mode),
        ),
        is_commercial=model.is_commercial,
        created_at=model.created_at,
    )


def _app_profile_entity(model: UserModel) -> AppProfile:
    return AppProfile(
        user_id=model.id,
        role=UserRole(model.role),
        status=UserStatus(model.status),
        display_name=model.display_name,
        gender=None if model.gender is None else Gender(model.gender),
        city_id=model.city_id,
        interest_ids=tuple(model.interest_ids),
        spoken_languages=tuple(SpokenLanguage(value) for value in model.spoken_languages),
        avatar_media_id=model.avatar_media_id,
        cover_media_id=model.cover_media_id,
        is_commercial=model.is_commercial,
        commercial_set_by=(
            None if model.commercial_set_by is None else CommercialSetBy(model.commercial_set_by)
        ),
        created_at=model.created_at,
    )


def _profile_values(change: ProfileChange) -> dict[str, Any]:
    values: dict[str, Any] = {}
    if change.display_name is not None:
        values["display_name"] = change.display_name
    if change.interest_ids is not None:
        values["interest_ids"] = list(change.interest_ids)
    if change.spoken_languages is not None:
        values["spoken_languages"] = [language.value for language in change.spoken_languages]
    if change.city_id is not None:
        values["city_id"] = change.city_id
    if change.is_gender_set:
        values["gender"] = None if change.gender is None else change.gender.value
    return values


class SqlAlchemyAccountRepository(AccountRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_account(self, user_id: UUID) -> AppAccount | None:
        model = await self._session.get(UserModel, user_id)
        return None if model is None else _app_account_entity(model)

    async def get_latest_consent_record(
        self, user_id: UUID, consent_type: ConsentType
    ) -> ConsentRecord | None:
        result = await self._session.execute(
            select(UserConsentRecordModel)
            .where(
                UserConsentRecordModel.user_id == user_id,
                UserConsentRecordModel.consent_type == consent_type.value,
            )
            .order_by(UserConsentRecordModel.recorded_at.desc(), UserConsentRecordModel.id.desc())
            .limit(1)
        )
        model = result.scalar_one_or_none()
        return None if model is None else _consent_record_entity(model)

    async def get_latest_acknowledgments(
        self, user_id: UUID
    ) -> Mapping[AcknowledgmentType, Acknowledgment]:
        return await _latest_acknowledgments(self._session, user_id)

    async def update_settings(self, user_id: UUID, change: SettingsChange, now: datetime) -> None:
        values: dict[str, Any] = {
            column: value.value
            for column, value in (
                ("interface_language", change.interface_language),
                ("effective_language", change.effective_language),
                ("feed_mode", change.feed_mode),
            )
            if value is not None
        }
        if not values:
            return
        await self._session.execute(
            update(UserModel).where(UserModel.id == user_id).values(**values, updated_at=now)
        )

    async def get_profile(self, user_id: UUID) -> AppProfile | None:
        result = await self._session.execute(select(UserModel).where(UserModel.id == user_id))
        model = result.scalar_one_or_none()
        return None if model is None else _app_profile_entity(model)

    async def lock_profile(self, user_id: UUID) -> AppProfile | None:
        result = await self._session.execute(
            select(UserModel)
            .where(UserModel.id == user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        model = result.scalar_one_or_none()
        return None if model is None else _app_profile_entity(model)

    async def update_profile(self, user_id: UUID, change: ProfileChange, now: datetime) -> None:
        values = _profile_values(change)
        if not values:
            return
        await self._session.execute(
            update(UserModel)
            .where(UserModel.id == user_id)
            .values(**values, updated_at=now)
            .execution_options(synchronize_session=False)
        )

    async def update_commercial(
        self, user_id: UUID, change: CommercialChange, now: datetime
    ) -> None:
        await self._session.execute(
            update(UserModel)
            .where(UserModel.id == user_id)
            .values(
                is_commercial=change.is_commercial,
                commercial_set_by=change.set_by.value,
                commercial_set_at=change.set_at,
                updated_at=now,
            )
            .execution_options(synchronize_session=False)
        )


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
        return await _insert_consent_record(self._session, user_id, record, now)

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
        return await _latest_acknowledgments(self._session, user_id)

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


_PERSON_COLUMNS = (
    UserModel.id,
    UserModel.display_name,
    UserModel.avatar_media_id,
    UserModel.status,
    UserModel.is_commercial,
)


def _person_entity(row: Any) -> Person:
    return Person(
        user_id=row.id,
        display_name=row.display_name,
        avatar_media_id=row.avatar_media_id,
        status=UserStatus(row.status),
        is_commercial=row.is_commercial,
    )


def _escape_like(query: str) -> str:
    return query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class SqlAlchemyPeopleRepository(PeopleRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_people(self, user_ids: Collection[UUID]) -> Sequence[Person]:
        if not user_ids:
            return []
        rows = await self._session.execute(
            select(*_PERSON_COLUMNS).where(UserModel.id.in_(set(user_ids)))
        )
        return [_person_entity(row) for row in rows]

    async def search_people(
        self, query: str, offset: int, limit: int
    ) -> tuple[Sequence[Person], int]:
        if offset < 0 or limit < 1:
            raise ValueError("offset must be >= 0 and limit >= 1")
        query = query.strip()
        if not query:
            return [], 0
        conditions = (
            UserModel.role == UserRole.USER.value,
            UserModel.status == UserStatus.ACTIVE.value,
            UserModel.display_name.ilike(f"%{_escape_like(query)}%", escape="\\"),
        )
        total = await self._session.scalar(
            select(func.count()).select_from(UserModel).where(*conditions)
        )
        rows = await self._session.execute(
            select(*_PERSON_COLUMNS)
            .where(*conditions)
            .order_by(func.similarity(UserModel.display_name, query).desc(), UserModel.id)
            .offset(offset)
            .limit(limit)
        )
        return [_person_entity(row) for row in rows], int(total or 0)


def _identity_flag_entity(model: UserIdentityFlagModel) -> IdentityFlag:
    return IdentityFlag(
        id=model.id,
        identity_hash=model.identity_hash,
        reason=IdentityFlagReason(model.reason),
        flagged_until=model.flagged_until,
        first_date_of_birth=model.first_date_of_birth,
        user_id=model.user_id,
        created_at=model.created_at,
    )


def _age_review_entity(model: UserAgeReviewModel) -> AgeReview:
    return AgeReview(
        id=model.id,
        flag_id=model.flag_id,
        identity_hash=model.identity_hash,
        attempted_date_of_birth=model.attempted_date_of_birth,
        status=AgeReviewStatus(model.status),
        created_at=model.created_at,
    )


class SqlAlchemyIdentityFlagRepository(IdentityFlagRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_active_flag(self, identity_hash: str, now: datetime) -> IdentityFlag | None:
        result = await self._session.execute(
            select(UserIdentityFlagModel)
            .where(
                UserIdentityFlagModel.identity_hash == identity_hash,
                UserIdentityFlagModel.flagged_until > now,
            )
            .order_by(UserIdentityFlagModel.flagged_until.desc(), UserIdentityFlagModel.id)
            .limit(1)
        )
        row = result.scalar_one_or_none()
        return _identity_flag_entity(row) if row is not None else None

    async def insert_flag(self, flag: NewIdentityFlag, now: datetime) -> IdentityFlag:
        result = await self._session.execute(
            insert(UserIdentityFlagModel)
            .values(
                id=uuid4(),
                identity_hash=flag.identity_hash,
                reason=flag.reason.value,
                flagged_until=flag.flagged_until,
                first_date_of_birth=flag.first_date_of_birth,
                user_id=flag.user_id,
                created_at=now,
            )
            .returning(UserIdentityFlagModel)
        )
        return _identity_flag_entity(result.scalar_one())

    async def insert_age_review(
        self, flag: IdentityFlag, attempted_date_of_birth: date, now: datetime
    ) -> AgeReview:
        result = await self._session.execute(
            insert(UserAgeReviewModel)
            .values(
                id=uuid4(),
                flag_id=flag.id,
                identity_hash=flag.identity_hash,
                attempted_date_of_birth=attempted_date_of_birth,
                status=AgeReviewStatus.OPEN.value,
                created_at=now,
            )
            .returning(UserAgeReviewModel)
        )
        return _age_review_entity(result.scalar_one())

    async def has_open_age_review(self, flag_id: UUID, attempted_date_of_birth: date) -> bool:
        result = await self._session.execute(
            select(
                exists().where(
                    UserAgeReviewModel.flag_id == flag_id,
                    UserAgeReviewModel.attempted_date_of_birth == attempted_date_of_birth,
                    UserAgeReviewModel.status == AgeReviewStatus.OPEN.value,
                )
            )
        )
        return bool(result.scalar_one())

    async def delete_age_reviews_decided_before(self, cutoff: datetime) -> int:
        result = await self._session.execute(
            delete(UserAgeReviewModel)
            .where(
                UserAgeReviewModel.decided_at.is_not(None),
                UserAgeReviewModel.decided_at < cutoff,
            )
            .returning(UserAgeReviewModel.id)
        )
        return len(result.scalars().all())

    async def delete_unreviewed_flags_expired_by(self, now: datetime) -> int:
        result = await self._session.execute(
            delete(UserIdentityFlagModel)
            .where(
                UserIdentityFlagModel.flagged_until <= now,
                ~exists().where(UserAgeReviewModel.flag_id == UserIdentityFlagModel.id),
            )
            .returning(UserIdentityFlagModel.id)
        )
        return len(result.scalars().all())


def _data_export_entity(model: UserDataExportModel) -> DataExport:
    return DataExport(
        id=model.id,
        user_id=model.user_id,
        source=DataExportSource(model.source),
        status=DataExportStatus(model.status),
        requested_at=model.requested_at,
        due_on=model.due_on,
        ready_at=model.ready_at,
        link_expires_at=model.link_expires_at,
        object_key=model.object_key,
        size_bytes=model.size_bytes,
        attempts=model.attempts,
    )


def _exported_account_entity(model: UserModel) -> ExportedAccount:
    return ExportedAccount(
        user_id=model.id,
        display_name=model.display_name,
        date_of_birth=model.date_of_birth,
        gender=None if model.gender is None else Gender(model.gender),
        city_id=model.city_id,
        interest_ids=tuple(model.interest_ids),
        spoken_languages=tuple(SpokenLanguage(value) for value in model.spoken_languages),
        is_commercial=model.is_commercial,
        commercial_set_by=(
            None if model.commercial_set_by is None else CommercialSetBy(model.commercial_set_by)
        ),
        created_at=model.created_at,
        settings=AccountSettings(
            interface_language=InterfaceLanguage(model.interface_language),
            effective_language=Language(model.effective_language),
            feed_mode=FeedMode(model.feed_mode),
        ),
        is_deleted=model.status == UserStatus.DELETED.value or model.deleted_at is not None,
    )


class SqlAlchemyDataExportRepository(DataExportRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def lock_user_exports(self, user_id: UUID) -> None:
        await self._session.execute(
            select(
                func.pg_advisory_xact_lock(func.hashtextextended(f"users.data_export:{user_id}", 0))
            )
        )

    async def get_latest(self, user_id: UUID) -> DataExport | None:
        result = await self._session.execute(
            select(UserDataExportModel)
            .where(UserDataExportModel.user_id == user_id)
            .order_by(UserDataExportModel.requested_at.desc(), UserDataExportModel.id.desc())
            .limit(1)
            .execution_options(populate_existing=True)
        )
        model = result.scalar_one_or_none()
        return None if model is None else _data_export_entity(model)

    async def insert(self, user_id: UUID, export: NewDataExport) -> DataExport:
        result = await self._session.execute(
            insert(UserDataExportModel)
            .values(
                id=uuid4(),
                user_id=user_id,
                source=export.source.value,
                status=DataExportStatus.PREPARING.value,
                requested_at=export.requested_at,
                due_on=export.due_on,
                attempts=0,
            )
            .returning(UserDataExportModel)
        )
        return _data_export_entity(result.scalar_one())

    async def get(self, export_id: UUID) -> DataExport | None:
        result = await self._session.execute(
            select(UserDataExportModel)
            .where(UserDataExportModel.id == export_id)
            .execution_options(populate_existing=True)
        )
        model = result.scalar_one_or_none()
        return None if model is None else _data_export_entity(model)

    async def lock(self, export_id: UUID) -> DataExport | None:
        result = await self._session.execute(
            select(UserDataExportModel)
            .where(UserDataExportModel.id == export_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        model = result.scalar_one_or_none()
        return None if model is None else _data_export_entity(model)

    async def bump_attempts(self, export_id: UUID) -> int:
        result = await self._session.execute(
            update(UserDataExportModel)
            .where(UserDataExportModel.id == export_id)
            .values(attempts=UserDataExportModel.attempts + 1)
            .returning(UserDataExportModel.attempts)
            .execution_options(synchronize_session=False)
        )
        return int(result.scalar_one())

    async def mark_ready(self, export_id: UUID, file: DataExportFile) -> None:
        await self._session.execute(
            update(UserDataExportModel)
            .where(UserDataExportModel.id == export_id)
            .values(
                status=DataExportStatus.READY.value,
                ready_at=file.ready_at,
                link_expires_at=file.link_expires_at,
                object_key=file.object_key,
                size_bytes=file.size_bytes,
            )
            .execution_options(synchronize_session=False)
        )

    async def lock_link_expired(
        self, now: datetime, *, limit: int, after: DataExport | None = None
    ) -> Sequence[DataExport]:
        statement = select(UserDataExportModel).where(
            UserDataExportModel.status == DataExportStatus.READY.value,
            UserDataExportModel.link_expires_at <= now,
        )
        if after is not None and after.link_expires_at is not None:
            statement = statement.where(
                tuple_(UserDataExportModel.link_expires_at, UserDataExportModel.id)
                > tuple_(after.link_expires_at, after.id)
            )
        result = await self._session.execute(
            statement.order_by(UserDataExportModel.link_expires_at, UserDataExportModel.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        )
        return [_data_export_entity(model) for model in result.scalars()]

    async def lock_open_for_user(self, user_id: UUID) -> Sequence[DataExport]:
        result = await self._session.execute(
            select(UserDataExportModel)
            .where(
                UserDataExportModel.user_id == user_id,
                UserDataExportModel.status.in_(
                    (DataExportStatus.PREPARING.value, DataExportStatus.READY.value)
                ),
            )
            .order_by(UserDataExportModel.requested_at, UserDataExportModel.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return [_data_export_entity(model) for model in result.scalars()]

    async def mark_expired(self, export_id: UUID) -> None:
        await self._session.execute(
            update(UserDataExportModel)
            .where(UserDataExportModel.id == export_id)
            .values(status=DataExportStatus.EXPIRED.value, object_key=None)
            .execution_options(synchronize_session=False)
        )

    async def get_exported_account(self, user_id: UUID) -> ExportedAccount | None:
        result = await self._session.execute(
            select(UserModel)
            .where(UserModel.id == user_id)
            .execution_options(populate_existing=True)
        )
        model = result.scalar_one_or_none()
        return None if model is None else _exported_account_entity(model)
