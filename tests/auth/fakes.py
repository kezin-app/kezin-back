"""In-memory doubles for auth application tests."""

from collections.abc import Callable, Sequence, Set
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4

from app.common.contracts.accounts import AccountSummary
from app.common.events.envelope import DomainEvent, EventEnvelope
from app.common.events.jobs import JobRequest
from app.common.exceptions.base import DependencyUnavailableError
from app.common.integrations.sms import SmsMessage, SmsReceipt
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import SortingMethod
from app.modules.auth.domain.entities import AuthIdentity, AuthSession, StaffCredentials
from app.modules.auth.domain.rules.phone_challenge import (
    ChallengeAttemptDecision,
    PhoneChallengeRecord,
    decide_challenge_attempt,
)
from app.modules.auth.domain.rules.staff_sign_in import FailedAttemptOutcome
from app.modules.auth.infrastructure.integrations.jwt_access_token_signer import (
    JwtAccessTokenSigner,
)

JWT_SECRET = "synthetic-unit-test-jwt-secret-of-32-bytes"
JWT_ALGORITHM = "HS256"


def access_token_signer() -> JwtAccessTokenSigner:
    return JwtAccessTokenSigner(
        secret=JWT_SECRET, algorithm=JWT_ALGORITHM, access_expire_minutes=15
    )


def account(
    user_id: UUID | None = None,
    *,
    role: str = "user",
    status: str = "active",
    version: int = 1,
    status_until: datetime | None = None,
    reason: str | None = None,
    case_id: UUID | None = None,
    deletion_due_on: date | None = None,
) -> AccountSummary:
    return AccountSummary(
        user_id=user_id or uuid4(),
        role=role,  # type: ignore[arg-type]
        status=status,  # type: ignore[arg-type]
        status_until=status_until,
        status_reason_code=reason,
        appeal_decision_id=case_id,
        deletion_due_on=deletion_due_on,
        authorization_version=version,
    )


def auth_session(
    user_id: UUID,
    *,
    session_id: UUID | None = None,
    scope: str = "full",
    kind: str = "app",
    refresh_token_hash: str | None = None,
    previous_refresh_token_hash: str | None = None,
    expires_at: datetime | None = None,
    revoked_at: datetime | None = None,
) -> AuthSession:
    now = datetime.now(UTC)
    return AuthSession(
        id=session_id or uuid4(),
        user_id=user_id,
        kind=kind,
        platform="ios",
        scope=scope,
        device_label="iPhone",
        app_version="1.0.0",
        refresh_token_hash=refresh_token_hash or uuid4().hex * 2,
        previous_refresh_token_hash=previous_refresh_token_hash,
        created_at=now,
        last_active_at=now,
        expires_at=expires_at or now + timedelta(days=30),
        revoked_at=revoked_at,
    )


class InMemoryAuthRepository:
    def __init__(self, *sessions: AuthSession) -> None:
        self.sessions: dict[UUID, AuthSession] = {session.id: session for session in sessions}
        self.reads: list[UUID] = []
        self.locked_users: list[UUID] = []
        self.phones: dict[UUID, str] = {}
        self.activity_days: dict[tuple[date, UUID], bool] = {}
        # (provider, subject) -> (user_id, email, verified_at)
        self.identities: dict[tuple[str, str], tuple[UUID, str | None, datetime]] = {}
        self.identity_change_locks: list[UUID] = []
        self.purge_batches: list[int] = []
        self.staff_credentials: dict[UUID, StaffCredentials] = {}
        self.locked_staff: list[UUID] = []
        self.locked_unknown_emails: list[str] = []

    async def add_session(self, session: AuthSession) -> None:
        self.sessions[session.id] = session

    async def get_session(self, session_id: UUID) -> AuthSession | None:
        self.reads.append(session_id)
        return self.sessions.get(session_id)

    async def get_session_by_refresh_hash_for_update(
        self, refresh_token_hash: str
    ) -> AuthSession | None:
        return next(
            (s for s in self.sessions.values() if s.refresh_token_hash == refresh_token_hash),
            None,
        )

    async def get_session_by_previous_refresh_hash_for_update(
        self, refresh_token_hash: str
    ) -> AuthSession | None:
        return next(
            (
                s
                for s in self.sessions.values()
                if s.previous_refresh_token_hash == refresh_token_hash
            ),
            None,
        )

    async def lock_active_session_ids(self, user_id: UUID) -> list[UUID]:
        self.locked_users.append(user_id)
        return sorted(
            s.id for s in self.sessions.values() if s.user_id == user_id and s.revoked_at is None
        )

    async def revoke_sessions(
        self,
        session_ids: Sequence[UUID],
        *,
        revoked_at: datetime,
        reason: str,
        revoked_by_session_id: UUID | None,
    ) -> list[UUID]:
        revoked = []
        for session_id in sorted(session_ids):
            session = self.sessions.get(session_id)
            if session is None or session.revoked_at is not None:
                continue
            self.sessions[session_id] = replace(
                session,
                revoked_at=revoked_at,
                revoke_reason=reason,
                revoked_by_session_id=revoked_by_session_id,
            )
            revoked.append(session_id)
        return revoked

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
        self.sessions[session_id] = replace(
            self.sessions[session_id],
            refresh_token_hash=refresh_token_hash,
            previous_refresh_token_hash=previous_refresh_token_hash,
            scope=scope,
            expires_at=expires_at,
            last_active_at=last_active_at,
        )

    def _active(self, user_id: UUID, now: datetime) -> list[AuthSession]:
        return [
            s
            for s in self.sessions.values()
            if s.user_id == user_id
            and s.kind == "app"
            and s.revoked_at is None
            and s.expires_at > now
        ]

    async def lock_active_app_session_ids(self, user_id: UUID, *, now: datetime) -> list[UUID]:
        self.locked_users.append(user_id)
        return sorted(s.id for s in self._active(user_id, now))

    async def count_active_sessions(self, user_id: UUID, *, now: datetime) -> int:
        return len(self._active(user_id, now))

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
        if sort_key not in ("created_at", "last_active_at"):
            raise InvalidSortKeyError(sort_key, ["created_at", "last_active_at"])
        rows = sorted(
            self._active(user_id, now),
            key=lambda s: (getattr(s, sort_key), s.id),
            reverse=sorting_method is SortingMethod.DESC,
        )
        return rows[offset : offset + limit]

    async def get_phone(self, user_id: UUID) -> str | None:
        bound = next(
            (
                subject
                for (provider, subject), (owner, _, _) in self.identities.items()
                if provider == "phone" and owner == user_id
            ),
            None,
        )
        return bound or self.phones.get(user_id)

    async def bind_phone_identity(
        self, *, user_id: UUID, phone: str, verified_at: datetime
    ) -> bool:
        if ("phone", phone) in self.identities or await self.get_phone(user_id) is not None:
            return False
        self.identities[("phone", phone)] = (user_id, None, verified_at)
        return True

    async def lock_identity_changes(self, user_id: UUID) -> None:
        self.identity_change_locks.append(user_id)

    async def lock_identities(self, user_ids: Sequence[UUID]) -> list[AuthIdentity]:
        self.locked_users.extend(sorted(user_ids))
        return [
            AuthIdentity(user_id=owner, provider=provider, subject=subject)
            for (provider, subject), (owner, _, _) in self.identities.items()
            if owner in user_ids
        ]

    async def move_identities(
        self, *, from_user_id: UUID, to_user_id: UUID, providers: Sequence[str]
    ) -> None:
        for key, (owner, email, verified_at) in list(self.identities.items()):
            if owner == from_user_id and key[0] in {str(p) for p in providers}:
                self.identities[key] = (to_user_id, email, verified_at)

    async def find_identity_user_id(self, provider: str, subject: str) -> UUID | None:
        bound = self.identities.get((str(provider), subject))
        return bound[0] if bound is not None else None

    async def delete_identity(self, provider: str, subject: str) -> None:
        self.identities.pop((str(provider), subject), None)

    async def add_identity(
        self,
        *,
        user_id: UUID,
        provider: str,
        subject: str,
        email: str | None,
        verified_at: datetime,
    ) -> bool:
        key = (str(provider), subject)
        if key in self.identities:
            return False
        self.identities[key] = (user_id, email, verified_at)
        return True

    async def add_activity_day(self, *, day: date, user_id: UUID, is_kz: bool) -> None:
        self.activity_days.setdefault((day, user_id), is_kz)

    async def delete_activity_days_before(self, day: date) -> int:
        purged = [key for key in self.activity_days if key[0] < day]
        for key in purged:
            del self.activity_days[key]
        return len(purged)

    async def delete_account_identities(self, user_id: UUID, *, keep_ids: Set[UUID]) -> int:
        """Identities here have no ids, so `keep_ids` never matches one."""
        removed = [key for key, value in self.identities.items() if value[0] == user_id]
        for key in removed:
            del self.identities[key]
        self.phones.pop(user_id, None)
        return len(removed)

    async def delete_account_sessions(self, user_id: UUID, *, keep_ids: Set[UUID]) -> int:
        removed = [
            session.id
            for session in self.sessions.values()
            if session.user_id == user_id and session.id not in keep_ids
        ]
        for session_id in removed:
            del self.sessions[session_id]
        return len(removed)

    async def delete_sessions_ended_before(self, cutoff: datetime, *, limit: int) -> int:
        ended = [
            session.id
            for session in sorted(self.sessions.values(), key=lambda session: session.id)
            if session.expires_at < cutoff
            or (session.revoked_at is not None and session.revoked_at < cutoff)
        ][:limit]
        for session_id in ended:
            del self.sessions[session_id]
        self.purge_batches.append(len(ended))
        return len(ended)

    async def add_staff_credentials(
        self,
        *,
        user_id: UUID,
        email: str,
        setup_token_hash: str,
        setup_token_expires_at: datetime,
        is_emergency: bool,
    ) -> bool:
        if user_id in self.staff_credentials or any(
            credentials.email == email for credentials in self.staff_credentials.values()
        ):
            return False
        self.staff_credentials[user_id] = staff_credentials(
            user_id,
            email=email,
            password_hash=None,
            setup_token_hash=setup_token_hash,
            setup_token_expires_at=setup_token_expires_at,
            is_emergency=is_emergency,
        )
        return True

    async def lock_staff_credentials(self, user_id: UUID) -> StaffCredentials | None:
        self.locked_staff.append(user_id)
        return self.staff_credentials.get(user_id)

    async def lock_staff_credentials_by_email(self, email: str) -> StaffCredentials | None:
        for credentials in self.staff_credentials.values():
            if credentials.email == email:
                self.locked_staff.append(credentials.user_id)
                return credentials
        return None

    async def lock_unknown_staff_email(self, email: str) -> None:
        self.locked_unknown_emails.append(email)

    async def lock_staff_credentials_by_setup_token_hash(
        self, setup_token_hash: str
    ) -> StaffCredentials | None:
        for credentials in self.staff_credentials.values():
            if credentials.setup_token_hash == setup_token_hash:
                self.locked_staff.append(credentials.user_id)
                return credentials
        return None

    async def record_staff_sign_in_failure(
        self, user_id: UUID, *, failed_attempts: int, locked_until: datetime | None
    ) -> None:
        self.staff_credentials[user_id] = replace(
            self.staff_credentials[user_id],
            failed_attempts=failed_attempts,
            locked_until=locked_until,
        )

    async def record_staff_sign_in_success(self, user_id: UUID, *, signed_in_at: datetime) -> None:
        self.staff_credentials[user_id] = replace(
            self.staff_credentials[user_id],
            failed_attempts=0,
            locked_until=None,
            last_sign_in_at=signed_in_at,
        )

    async def set_staff_password(
        self, user_id: UUID, *, password_hash: str, password_set_at: datetime
    ) -> None:
        self.staff_credentials[user_id] = replace(
            self.staff_credentials[user_id],
            password_hash=password_hash,
            password_set_at=password_set_at,
            setup_token_hash=None,
            setup_token_expires_at=None,
            failed_attempts=0,
            locked_until=None,
        )

    async def replace_setup_link(
        self, user_id: UUID, *, setup_token_hash: str, setup_token_expires_at: datetime
    ) -> None:
        self.staff_credentials[user_id] = replace(
            self.staff_credentials[user_id],
            setup_token_hash=setup_token_hash,
            setup_token_expires_at=setup_token_expires_at,
            password_hash=None,
            password_set_at=None,
            failed_attempts=0,
            locked_until=None,
        )

    async def set_staff_disabled_at(self, user_id: UUID, disabled_at: datetime | None) -> None:
        self.staff_credentials[user_id] = replace(
            self.staff_credentials[user_id], disabled_at=disabled_at
        )

    async def list_staff_credentials(self, user_ids: Sequence[UUID]) -> list[StaffCredentials]:
        return [
            self.staff_credentials[user_id]
            for user_id in sorted(set(user_ids))
            if user_id in self.staff_credentials
        ]

    async def clear_expired_setup_tokens(self, now: datetime) -> int:
        cleared = 0
        for user_id, credentials in list(self.staff_credentials.items()):
            if (
                credentials.setup_token_hash is not None
                and credentials.setup_token_expires_at is not None
                and credentials.setup_token_expires_at <= now
            ):
                self.staff_credentials[user_id] = replace(
                    credentials, setup_token_hash=None, setup_token_expires_at=None
                )
                cleared += 1
        return cleared

    async def delete_staff_credentials(self, user_id: UUID) -> int:
        return 1 if self.staff_credentials.pop(user_id, None) is not None else 0


def staff_credentials(
    user_id: UUID | None = None,
    *,
    email: str = "staff@example.com",
    password_hash: str | None = "$2b$12$synthetic",
    setup_token_hash: str | None = None,
    setup_token_expires_at: datetime | None = None,
    failed_attempts: int = 0,
    locked_until: datetime | None = None,
    is_emergency: bool = False,
    disabled_at: datetime | None = None,
    last_sign_in_at: datetime | None = None,
) -> StaffCredentials:
    return StaffCredentials(
        user_id=user_id or uuid4(),
        email=email,
        password_hash=password_hash,
        password_set_at=None if password_hash is None else datetime(2026, 11, 1, tzinfo=UTC),
        setup_token_hash=setup_token_hash,
        setup_token_expires_at=setup_token_expires_at,
        failed_attempts=failed_attempts,
        locked_until=locked_until,
        is_emergency=is_emergency,
        disabled_at=disabled_at,
        last_sign_in_at=last_sign_in_at,
        created_at=datetime(2026, 11, 1, tzinfo=UTC),
    )


class AccountReaderStub:
    def __init__(self, *accounts: AccountSummary) -> None:
        self.accounts = {summary.user_id: summary for summary in accounts}
        self.reads: list[UUID] = []

    async def get_account_summary(self, user_id: UUID) -> AccountSummary | None:
        self.reads.append(user_id)
        return self.accounts.get(user_id)


class ConsentReaderStub:
    def __init__(self, *, pending: bool = False) -> None:
        self.pending = pending
        self.reads: list[UUID] = []

    async def has_pending_consents(self, user_id: UUID) -> bool:
        self.reads.append(user_id)
        return self.pending


class OutboxSpy:
    def __init__(self) -> None:
        self.events: list[DomainEvent] = []

    async def emit(self, event: DomainEvent) -> EventEnvelope:
        self.events.append(event)
        return EventEnvelope(
            outbox_id=uuid4(),
            name=event.name,
            version=event.version,
            occurred_at=datetime.now(UTC),
            aggregate_type=event.aggregate_type,
            aggregate_id=event.aggregate_id,
            aggregate_seq=len(self.events),
            payload=event.payload,
        )

    async def request_job(self, request: JobRequest) -> UUID:
        raise NotImplementedError


class UnitOfWorkSpy:
    def __init__(self) -> None:
        self.commits = 0
        self.rollbacks = 0

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        self.rollbacks += 1


class InMemoryPhoneChallengeStore:
    """`PhoneChallengeStore` over a dict, applying the real attempt rule."""

    def __init__(self) -> None:
        self.records: dict[UUID, PhoneChallengeRecord] = {}
        self.fail = False

    async def save(self, record: PhoneChallengeRecord, *, now: datetime) -> None:
        if self.fail:
            raise DependencyUnavailableError("redis")
        self.records[record.challenge_id] = record

    async def delete(self, challenge_id: UUID) -> None:
        self.records.pop(challenge_id, None)

    async def attempt(
        self, challenge_id: UUID, *, code_matches: Callable[[str], bool], now: datetime
    ) -> ChallengeAttemptDecision:
        decision = decide_challenge_attempt(
            self.records.get(challenge_id), code_matches=code_matches, now=now
        )
        if decision.deletes_record:
            self.records.pop(challenge_id, None)
        elif decision.replacement is not None:
            self.records[challenge_id] = decision.replacement
        return decision


class SmsProviderSpy:
    def __init__(self, *, error: Exception | None = None) -> None:
        self.messages: list[SmsMessage] = []
        self.error = error

    async def send(self, message: SmsMessage) -> SmsReceipt:
        if self.error is not None:
            raise self.error
        self.messages.append(message)
        return SmsReceipt(message_id="synthetic")


class FakeStaffPasswordHasher:
    """A reversible stand-in for bcrypt; counts comparisons, dummy ones included."""

    def __init__(self) -> None:
        self.verifications: list[str | None] = []

    async def hash(self, password: str) -> str:
        return f"fake-hash:{password}"

    async def verify(self, password: str, password_hash: str | None) -> bool:
        self.verifications.append(password_hash)
        return password_hash is not None and password_hash == f"fake-hash:{password}"


class UnknownEmailAttemptStoreFake:
    def __init__(self) -> None:
        self.entries: dict[str, FailedAttemptOutcome] = {}

    async def get(self, email: str) -> FailedAttemptOutcome | None:
        return self.entries.get(email)

    async def save(self, email: str, attempts: FailedAttemptOutcome) -> None:
        self.entries[email] = attempts


class StaffActivityStoreSpy:
    def __init__(self, *, fail: bool = False) -> None:
        self.recorded: dict[UUID, datetime] = {}
        self.fail = fail

    async def record(self, session_id: UUID, *, at: datetime) -> None:
        if self.fail:
            raise DependencyUnavailableError("redis")
        self.recorded[session_id] = at

    async def get(self, session_id: UUID) -> datetime | None:
        if self.fail:
            raise DependencyUnavailableError("redis")
        return self.recorded.get(session_id)

    async def touch(self, session_id: UUID, *, at: datetime) -> bool:
        if self.fail:
            raise DependencyUnavailableError("redis")
        if session_id not in self.recorded:
            return False
        self.recorded[session_id] = at
        return True
