from collections.abc import Sequence, Set
from datetime import date, datetime
from uuid import UUID

from sqlalchemy import delete, func, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.pagination.schemas import SortingMethod
from app.common.pagination.sqlalchemy import apply_sorting
from app.modules.auth.domain.entities import AuthIdentity, AuthSession
from app.modules.auth.domain.enums import AuthIdentityProvider, SessionKind
from app.modules.auth.domain.interfaces.repositories import AuthRepository
from app.modules.auth.infrastructure.persistence.sqlalchemy_models import (
    AuthIdentityModel,
    AuthSessionModel,
    UserActivityDayModel,
)


def _session_entity(model: AuthSessionModel) -> AuthSession:
    return AuthSession(
        id=model.id,
        user_id=model.user_id,
        kind=model.kind,
        platform=model.platform,
        scope=model.scope,
        device_label=model.device_label,
        app_version=model.app_version,
        refresh_token_hash=model.refresh_token_hash,
        previous_refresh_token_hash=model.previous_refresh_token_hash,
        created_at=model.created_at,
        last_active_at=model.last_active_at,
        expires_at=model.expires_at,
        revoked_at=model.revoked_at,
        revoke_reason=model.revoke_reason,
        revoked_by_session_id=model.revoked_by_session_id,
    )


# Sort keys of `auth_list_sessions` (auth.yaml); any other key is INVALID_SORT_KEY.
_SESSION_LIST_SORT_COLUMNS = {
    "created_at": AuthSessionModel.created_at,
    "last_active_at": AuthSessionModel.last_active_at,
}


class SqlAlchemyAuthRepository(AuthRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add_session(self, session: AuthSession) -> None:
        self._session.add(
            AuthSessionModel(
                id=session.id,
                user_id=session.user_id,
                kind=session.kind,
                platform=session.platform,
                scope=session.scope,
                device_label=session.device_label,
                app_version=session.app_version,
                refresh_token_hash=session.refresh_token_hash,
                previous_refresh_token_hash=session.previous_refresh_token_hash,
                created_at=session.created_at,
                last_active_at=session.last_active_at,
                expires_at=session.expires_at,
                revoked_at=session.revoked_at,
                revoke_reason=session.revoke_reason,
                revoked_by_session_id=session.revoked_by_session_id,
            )
        )
        await self._session.flush()

    async def get_session(self, session_id: UUID) -> AuthSession | None:
        row = await self._session.get(AuthSessionModel, session_id, populate_existing=True)
        return _session_entity(row) if row is not None else None

    async def get_session_by_refresh_hash_for_update(
        self, refresh_token_hash: str
    ) -> AuthSession | None:
        return await self._one_for_update(AuthSessionModel.refresh_token_hash == refresh_token_hash)

    async def get_session_by_previous_refresh_hash_for_update(
        self, refresh_token_hash: str
    ) -> AuthSession | None:
        return await self._one_for_update(
            AuthSessionModel.previous_refresh_token_hash == refresh_token_hash
        )

    async def lock_active_session_ids(self, user_id: UUID) -> list[UUID]:
        result = await self._session.execute(
            select(AuthSessionModel.id)
            .where(AuthSessionModel.user_id == user_id, AuthSessionModel.revoked_at.is_(None))
            .order_by(AuthSessionModel.id)
            .with_for_update()
        )
        return list(result.scalars().all())

    async def lock_active_app_session_ids(self, user_id: UUID, *, now: datetime) -> list[UUID]:
        result = await self._session.execute(
            select(AuthSessionModel.id)
            .where(*self._active_conditions(user_id, now))
            .order_by(AuthSessionModel.id)
            .with_for_update()
        )
        return list(result.scalars().all())

    async def revoke_sessions(
        self,
        session_ids: Sequence[UUID],
        *,
        revoked_at: datetime,
        reason: str,
        revoked_by_session_id: UUID | None,
    ) -> list[UUID]:
        if not session_ids:
            return []
        result = await self._session.execute(
            update(AuthSessionModel)
            .where(
                AuthSessionModel.id.in_(list(session_ids)),
                AuthSessionModel.revoked_at.is_(None),
            )
            .values(
                revoked_at=revoked_at,
                revoke_reason=reason,
                revoked_by_session_id=revoked_by_session_id,
            )
            .returning(AuthSessionModel.id)
            .execution_options(synchronize_session=False)
        )
        return sorted(result.scalars().all())

    async def rotate_refresh_token(
        self,
        session_id: UUID,
        *,
        refresh_token_hash: str,
        previous_refresh_token_hash: str,
        scope: str,
        expires_at: datetime,
        last_active_at: datetime,
    ) -> None:
        await self._session.execute(
            update(AuthSessionModel)
            .where(AuthSessionModel.id == session_id)
            .values(
                refresh_token_hash=refresh_token_hash,
                previous_refresh_token_hash=previous_refresh_token_hash,
                scope=scope,
                expires_at=expires_at,
                last_active_at=last_active_at,
            )
            .execution_options(synchronize_session=False)
        )

    async def count_active_sessions(self, user_id: UUID, *, now: datetime) -> int:
        result = await self._session.execute(
            select(func.count())
            .select_from(AuthSessionModel)
            .where(*self._active_conditions(user_id, now))
        )
        return int(result.scalar_one() or 0)

    async def list_active_sessions(
        self,
        user_id: UUID,
        *,
        now: datetime,
        offset: int,
        limit: int,
        sort_key: str,
        sorting_method: SortingMethod,
    ) -> list[AuthSession]:
        stmt = apply_sorting(
            select(AuthSessionModel).where(*self._active_conditions(user_id, now)),
            sort_key=sort_key,
            sorting_method=sorting_method,
            sort_columns=_SESSION_LIST_SORT_COLUMNS,
        )
        # The id, in the same direction, keeps the order stable across pages on a tie.
        tie_break = (
            AuthSessionModel.id.asc()
            if sorting_method == SortingMethod.ASC
            else AuthSessionModel.id.desc()
        )
        result = await self._session.execute(stmt.order_by(tie_break).offset(offset).limit(limit))
        return [_session_entity(row) for row in result.scalars().all()]

    async def get_phone(self, user_id: UUID) -> str | None:
        result = await self._session.execute(
            select(AuthIdentityModel.subject).where(
                AuthIdentityModel.user_id == user_id,
                AuthIdentityModel.provider == AuthIdentityProvider.PHONE.value,
            )
        )
        return result.scalar_one_or_none()

    async def find_identity_user_id(
        self, provider: AuthIdentityProvider, subject: str
    ) -> UUID | None:
        result = await self._session.execute(
            select(AuthIdentityModel.user_id).where(
                AuthIdentityModel.provider == provider.value,
                AuthIdentityModel.subject == subject,
            )
        )
        return result.scalar_one_or_none()

    async def delete_identity(self, provider: AuthIdentityProvider, subject: str) -> None:
        await self._session.execute(
            delete(AuthIdentityModel).where(
                AuthIdentityModel.provider == provider.value,
                AuthIdentityModel.subject == subject,
            )
        )

    async def add_identity(
        self,
        *,
        user_id: UUID,
        provider: AuthIdentityProvider,
        subject: str,
        email: str | None,
        verified_at: datetime,
    ) -> bool:
        # ON CONFLICT on the identity's unique key: a bound identity answers False without an
        # IntegrityError, so the caller's transaction stays usable. Any other conflict (one
        # identity per provider per account) still raises: the caller broke the port's rules.
        result = await self._session.execute(
            insert(AuthIdentityModel)
            .values(
                user_id=user_id,
                provider=provider.value,
                subject=subject,
                email=email,
                verified_at=verified_at,
            )
            .on_conflict_do_nothing(constraint="uq_auth_identities_provider_subject")
            .returning(AuthIdentityModel.id)
        )
        return result.scalar_one_or_none() is not None

    async def bind_phone_identity(
        self, *, user_id: UUID, phone: str, verified_at: datetime
    ) -> bool:
        # ON CONFLICT without a target: the phone bound to another account
        # (`uq_auth_identities_provider_subject`) and a phone the user already has
        # (`uq_auth_identities_user_provider`) both answer False without an IntegrityError; the
        # caller tells them apart. It relies on these being the table's only unique keys besides
        # the primary key (tests/auth/integration/test_identity_reader_integration.py asserts
        # it); a new unique constraint must revisit this method.
        result = await self._session.execute(
            insert(AuthIdentityModel)
            .values(
                user_id=user_id,
                provider=AuthIdentityProvider.PHONE.value,
                subject=phone,
                email=None,
                verified_at=verified_at,
            )
            .on_conflict_do_nothing()
            .returning(AuthIdentityModel.id)
        )
        return result.scalar_one_or_none() is not None

    async def lock_identity_changes(self, user_id: UUID) -> None:
        await self._session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"auth:identity:{user_id}"},
        )

    async def lock_identities(self, user_ids: Sequence[UUID]) -> list[AuthIdentity]:
        if not user_ids:
            return []
        result = await self._session.execute(
            select(AuthIdentityModel.user_id, AuthIdentityModel.provider, AuthIdentityModel.subject)
            .where(AuthIdentityModel.user_id.in_(set(user_ids)))
            .order_by(AuthIdentityModel.id)
            .with_for_update()
        )
        return [
            AuthIdentity(user_id=row.user_id, provider=row.provider, subject=row.subject)
            for row in result
        ]

    async def move_identities(
        self,
        *,
        from_user_id: UUID,
        to_user_id: UUID,
        providers: Sequence[AuthIdentityProvider],
    ) -> None:
        if not providers:
            return
        await self._session.execute(
            update(AuthIdentityModel)
            .where(
                AuthIdentityModel.user_id == from_user_id,
                AuthIdentityModel.provider.in_([provider.value for provider in providers]),
            )
            .values(user_id=to_user_id)
            .execution_options(synchronize_session=False)
        )

    async def add_activity_day(self, *, day: date, user_id: UUID, is_kz: bool) -> None:
        await self._session.execute(
            insert(UserActivityDayModel)
            .values(day=day, user_id=user_id, is_kz=is_kz)
            .on_conflict_do_nothing(
                index_elements=[UserActivityDayModel.day, UserActivityDayModel.user_id]
            )
        )

    async def delete_activity_days_before(self, day: date) -> int:
        result = await self._session.execute(
            delete(UserActivityDayModel)
            .where(UserActivityDayModel.day < day)
            .returning(UserActivityDayModel.day)
        )
        return len(result.all())

    async def delete_account_identities(self, user_id: UUID, *, keep_ids: Set[UUID]) -> int:
        statement = delete(AuthIdentityModel).where(AuthIdentityModel.user_id == user_id)
        if keep_ids:
            statement = statement.where(AuthIdentityModel.id.not_in(keep_ids))
        result = await self._session.execute(
            statement.returning(AuthIdentityModel.id).execution_options(synchronize_session=False)
        )
        return len(result.all())

    async def delete_account_sessions(self, user_id: UUID, *, keep_ids: Set[UUID]) -> int:
        statement = delete(AuthSessionModel).where(AuthSessionModel.user_id == user_id)
        if keep_ids:
            statement = statement.where(AuthSessionModel.id.not_in(keep_ids))
        result = await self._session.execute(
            statement.returning(AuthSessionModel.id).execution_options(synchronize_session=False)
        )
        return len(result.all())

    async def delete_sessions_ended_before(self, cutoff: datetime, *, limit: int) -> int:
        batch = (
            select(AuthSessionModel.id)
            .where(
                or_(
                    AuthSessionModel.expires_at < cutoff,
                    AuthSessionModel.revoked_at < cutoff,
                )
            )
            .limit(limit)
            .with_for_update(skip_locked=True)
            .scalar_subquery()
        )
        result = await self._session.execute(
            delete(AuthSessionModel)
            .where(AuthSessionModel.id.in_(batch))
            .returning(AuthSessionModel.id)
            .execution_options(synchronize_session=False)
        )
        return len(result.all())

    @staticmethod
    def _active_conditions(user_id: UUID, now: datetime) -> list:
        return [
            AuthSessionModel.user_id == user_id,
            AuthSessionModel.kind == SessionKind.APP.value,
            AuthSessionModel.revoked_at.is_(None),
            AuthSessionModel.expires_at > now,
        ]

    async def _one_for_update(self, condition) -> AuthSession | None:
        result = await self._session.execute(
            select(AuthSessionModel)
            .where(condition)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        row = result.scalar_one_or_none()
        return _session_entity(row) if row is not None else None
