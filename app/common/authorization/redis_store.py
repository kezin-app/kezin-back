"""Redis access-state cache read by request validation (auth-design.md "Redis state").

Keys:
- `authz:user:{user_id}:version`: newest `authorization_version` written for the user; never
  moves backwards, no expiry.
- `auth:session:{session_id}`: session state from `auth_sessions`, or a revocation tombstone
  written by every revocation; TTL `AUTH_ACCESS_STATE_CACHE_TTL_SECONDS`. A read-through write
  uses `SET NX`, so a request that read the row before a revocation never replaces the
  tombstone, and the refresh's forget deletes only a state that is not a tombstone.
- `auth:account:{user_id}:{version}`: `AccountSummary` read through `AccountReader` for that
  `authorization_version`; same TTL.
"""

import json
from collections.abc import Awaitable, Iterable
from datetime import date, datetime
from typing import Any, cast, get_args
from uuid import UUID

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.common.authorization.entities import CachedAccessState, CachedSessionState
from app.common.authorization.repositories import AccessStateStore
from app.common.contracts.accounts import AccountRole, AccountStatus, AccountSummary
from app.common.exceptions.base import DependencyUnavailableError, InvalidDependencyStateError

_DEPENDENCY = "redis"


def user_version_key(user_id: UUID) -> str:
    return f"authz:user:{user_id}:version"


def session_state_key(session_id: UUID) -> str:
    return f"auth:session:{session_id}"


def account_summary_key(user_id: UUID, authorization_version: int) -> str:
    return f"auth:account-summary:{user_id}:{authorization_version}"


_SET_VERSION_IF_GREATER = """
local current = redis.call('GET', KEYS[1])
if not current or tonumber(ARGV[1]) > tonumber(current) then
    redis.call('SET', KEYS[1], ARGV[1])
    return ARGV[1]
end
return current
"""

_FORGET_UNLESS_REVOKED = """
for _, key in ipairs(KEYS) do
    if redis.call('GET', key) ~= ARGV[1] then
        redis.call('DEL', key)
    end
end
return 0
"""


def _text(value: str | bytes) -> str:
    return value.decode("utf-8") if isinstance(value, bytes) else value


def _optional_datetime(value: object) -> datetime | None:
    return None if value is None else datetime.fromisoformat(str(value))


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise ValueError("cached time without a time zone")
    return value


def encode_session_state(state: CachedSessionState) -> str:
    return json.dumps(
        {
            "user_id": str(state.user_id),
            "kind": state.kind,
            "expires_at": state.expires_at.isoformat(),
            "revoked": state.revoked,
        }
    )


def is_revoked_session_tombstone(raw: str | bytes) -> bool:
    return json.loads(_text(raw)) == {"revoked": True}


def decode_session_state(raw: str | bytes) -> CachedSessionState:
    data = json.loads(_text(raw))
    revoked = data["revoked"]
    if not isinstance(revoked, bool):
        raise ValueError("revoked is not a boolean")
    return CachedSessionState(
        user_id=UUID(str(data["user_id"])),
        kind=str(data["kind"]),
        expires_at=_aware(datetime.fromisoformat(str(data["expires_at"]))),
        revoked=revoked,
    )


def encode_account_summary(summary: AccountSummary) -> str:
    return json.dumps(
        {
            "user_id": str(summary.user_id),
            "role": summary.role,
            "status": summary.status,
            "status_until": (
                summary.status_until.isoformat() if summary.status_until is not None else None
            ),
            "status_reason_code": summary.status_reason_code,
            "appeal_decision_id": (
                str(summary.appeal_decision_id) if summary.appeal_decision_id is not None else None
            ),
            "deletion_due_on": (
                summary.deletion_due_on.isoformat() if summary.deletion_due_on is not None else None
            ),
            "authorization_version": summary.authorization_version,
        }
    )


_ROLES = frozenset(get_args(AccountRole))
_STATUSES = frozenset(get_args(AccountStatus))
REVOKED_SESSION_TOMBSTONE = json.dumps({"revoked": True})


def decode_account_summary(raw: str | bytes) -> AccountSummary:
    data: dict[str, Any] = json.loads(_text(raw))
    role = data["role"]
    status = data["status"]
    version = data["authorization_version"]
    reason = data["status_reason_code"]
    if role not in _ROLES or status not in _STATUSES:
        raise ValueError("unknown role or status")
    if isinstance(version, bool) or not isinstance(version, int):
        raise ValueError("authorization_version is not an integer")
    if reason is not None and not isinstance(reason, str):
        raise ValueError("status_reason_code is not a string")
    status_until = _optional_datetime(data["status_until"])
    decision_id = data["appeal_decision_id"]
    due_on = data["deletion_due_on"]
    return AccountSummary(
        user_id=UUID(str(data["user_id"])),
        role=role,
        status=status,
        status_until=_aware(status_until) if status_until is not None else None,
        status_reason_code=reason,
        appeal_decision_id=UUID(str(decision_id)) if decision_id is not None else None,
        deletion_due_on=date.fromisoformat(str(due_on)) if due_on is not None else None,
        authorization_version=version,
    )


class RedisAccessStateStore(AccessStateStore):
    def __init__(self, redis: Redis, *, ttl_seconds: int) -> None:
        if ttl_seconds < 1:
            raise ValueError("the access-state cache TTL must be at least one second")
        self._redis = redis
        self._ttl = ttl_seconds

    async def get(
        self, user_id: UUID, session_id: UUID, authorization_version: int
    ) -> CachedAccessState:
        try:
            raw_version, raw_session, raw_account = await self._redis.mget(
                user_version_key(user_id),
                session_state_key(session_id),
                account_summary_key(user_id, authorization_version),
            )
        except RedisError as exc:
            raise DependencyUnavailableError(_DEPENDENCY) from exc
        try:
            current_version = int(_text(raw_version)) if raw_version is not None else None
            session_revoked = raw_session is not None and is_revoked_session_tombstone(raw_session)
            session = (
                decode_session_state(raw_session)
                if raw_session is not None and not session_revoked
                else None
            )
            account = decode_account_summary(raw_account) if raw_account is not None else None
        except (KeyError, TypeError, ValueError, UnicodeDecodeError) as exc:
            raise InvalidDependencyStateError(_DEPENDENCY) from exc
        if account is not None and (
            account.user_id != user_id or account.authorization_version != authorization_version
        ):
            raise InvalidDependencyStateError(_DEPENDENCY)
        return CachedAccessState(current_version, session, account, session_revoked)

    async def cache_session(self, session_id: UUID, state: CachedSessionState) -> None:
        try:
            await self._redis.set(
                session_state_key(session_id), encode_session_state(state), ex=self._ttl, nx=True
            )
        except RedisError as exc:
            raise DependencyUnavailableError(_DEPENDENCY) from exc

    async def cache_account(self, summary: AccountSummary) -> None:
        try:
            await self._set_authorization_version_if_greater(
                summary.user_id, summary.authorization_version
            )
            await self._redis.set(
                account_summary_key(summary.user_id, summary.authorization_version),
                encode_account_summary(summary),
                ex=self._ttl,
            )
        except RedisError as exc:
            raise DependencyUnavailableError(_DEPENDENCY) from exc

    async def set_authorization_version(self, user_id: UUID, version: int) -> None:
        try:
            await self._set_authorization_version_if_greater(user_id, version)
        except RedisError as exc:
            raise DependencyUnavailableError(_DEPENDENCY) from exc

    async def mark_sessions_revoked(self, session_ids: Iterable[UUID]) -> None:
        keys = [session_state_key(session_id) for session_id in session_ids]
        if not keys:
            return
        try:
            async with self._redis.pipeline(transaction=True) as pipe:
                for key in keys:
                    pipe.set(key, REVOKED_SESSION_TOMBSTONE, ex=self._ttl)
                await pipe.execute()
        except RedisError as exc:
            raise DependencyUnavailableError(_DEPENDENCY) from exc

    async def forget_sessions(self, session_ids: Iterable[UUID]) -> None:
        keys = [session_state_key(session_id) for session_id in session_ids]
        if not keys:
            return
        try:
            await cast(
                Awaitable[object],
                self._redis.eval(
                    _FORGET_UNLESS_REVOKED, len(keys), *keys, REVOKED_SESSION_TOMBSTONE
                ),
            )
        except RedisError as exc:
            raise DependencyUnavailableError(_DEPENDENCY) from exc

    async def _set_authorization_version_if_greater(self, user_id: UUID, version: int) -> None:
        await cast(
            Awaitable[object],
            self._redis.eval(_SET_VERSION_IF_GREATER, 1, user_version_key(user_id), str(version)),
        )
