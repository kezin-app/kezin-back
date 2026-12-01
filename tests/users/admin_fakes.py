"""In-memory doubles of the staff user search and profile (admin foundation stories 13-6+)."""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from typing import Any, cast
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.contracts.audit import AuditAccessInput, AuditActionInput
from app.common.contracts.identity import IdentityProvider, PhoneStatus
from app.common.contracts.open_matters import OpenMatter
from app.common.pagination.schemas import SortingMethod
from app.modules.users.domain.entities import (
    AdminAgeReviewRecord,
    AdminLegalHoldRecord,
    AdminUserRecord,
    AdminUserRow,
    AdminUserSearch,
    AgeReviewDecision,
    StaffRef,
)
from app.modules.users.domain.enums import AgeReviewStatus, InterfaceLanguage, UserRole, UserStatus
from tests.users.fakes import SYNTHETIC_CITY_ID

NOW = datetime(2026, 12, 1, 6, 0, tzinfo=UTC)
DB_SESSION = cast(AsyncSession, object())


def principal(role: StaffRole) -> StaffPrincipal:
    return StaffPrincipal(uuid4(), uuid4(), role, 1)


class AuditSpy:
    """Records every entry; `fail_access` makes the access write fail."""

    def __init__(self, *, fail_access: bool = False) -> None:
        self.actions: list[AuditActionInput] = []
        self.accesses: list[AuditAccessInput] = []
        self._fail_access = fail_access

    async def record_action(self, session: AsyncSession, entry: AuditActionInput) -> UUID:
        self.actions.append(entry)
        return uuid4()

    async def record_access(self, session: AsyncSession, entry: AuditAccessInput) -> UUID:
        if self._fail_access:
            raise RuntimeError("audit down")
        self.accesses.append(entry)
        return uuid4()


class _OwnSession:
    def __init__(self) -> None:
        self.info: dict[str, Any] = {}

    async def __aenter__(self) -> _OwnSession:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def commit(self) -> None:
        return None

    async def rollback(self) -> None:
        return None


class _CredentialsFake:
    async def get_staff_accounts(self, user_ids: Sequence[UUID]) -> dict[UUID, Any]:
        return {user_id: type("Account", (), {"is_emergency": False})() for user_id in user_ids}


def audit_context(spy: AuditSpy) -> AdminAuditContext:
    return AdminAuditContext(
        service=cast(Any, spy),
        session_maker=cast(Any, lambda: _OwnSession()),
        credentials=cast(Any, _CredentialsFake()),
    )


def make_record(
    user_id: UUID | None = None,
    *,
    role: UserRole = UserRole.USER,
    status: UserStatus = UserStatus.ACTIVE,
    city_id: UUID | None = SYNTHETIC_CITY_ID,
    display_name: str | None = "Anna",
) -> AdminUserRecord:
    return AdminUserRecord(
        user_id=user_id or uuid4(),
        role=role,
        status=status,
        status_until=None,
        status_reason_code=None,
        status_case_id=None,
        display_name=display_name,
        avatar_media_id=None,
        cover_media_id=None,
        city_id=city_id,
        interface_language=InterfaceLanguage.SYSTEM,
        is_commercial=False,
        commercial_set_by=None,
        deletion_due_on=None,
        created_at=NOW,
    )


@dataclass
class AdminUserRepositoryFake:
    records: dict[UUID, AdminUserRecord] = field(default_factory=dict)
    holds: list[AdminLegalHoldRecord] = field(default_factory=list)
    staff: dict[UUID, StaffRef] = field(default_factory=dict)
    searches: list[AdminUserSearch] = field(default_factory=list)

    async def search_users(
        self,
        search: AdminUserSearch,
        *,
        offset: int,
        limit: int,
        sort_key: str,
        sorting_method: SortingMethod,
    ) -> tuple[Sequence[AdminUserRow], int]:
        self.searches.append(search)
        rows = [
            AdminUserRow(
                user_id=record.user_id,
                role=record.role,
                status=record.status,
                display_name=record.display_name,
                avatar_media_id=record.avatar_media_id,
                created_at=record.created_at,
            )
            for record in self.records.values()
            if (record.role is not UserRole.USER) is search.staff
            and (search.user_ids is None or record.user_id in search.user_ids)
        ]
        return rows[offset : offset + limit], len(rows)

    async def get_user_record(self, user_id: UUID) -> AdminUserRecord | None:
        return self.records.get(user_id)

    async def list_legal_holds(self, user_id: UUID) -> Sequence[AdminLegalHoldRecord]:
        return [hold for hold in self.holds if hold.user_id == user_id]

    async def get_staff_refs(self, user_ids: Collection[UUID]) -> Mapping[UUID, StaffRef]:
        return {user_id: self.staff[user_id] for user_id in user_ids if user_id in self.staff}


class IdentityReaderFake:
    def __init__(
        self,
        *,
        phones: Mapping[UUID, str] | None = None,
        methods: tuple[IdentityProvider, ...] = ("phone",),
    ) -> None:
        self.phones = dict(phones or {})
        self.methods = methods

    async def get_sign_in_methods(self, user_id: UUID) -> tuple[IdentityProvider, ...]:
        return self.methods

    async def get_phone_status(self, user_ids: Sequence[UUID]) -> dict[UUID, PhoneStatus]:
        return {
            user_id: PhoneStatus(user_id in self.phones, self.phones.get(user_id))
            for user_id in user_ids
        }

    async def find_user_id_by_phone(self, phone_e164: str) -> UUID | None:
        return next((user for user, phone in self.phones.items() if phone == phone_e164), None)

    async def get_phone(self, user_id: UUID) -> str | None:
        return self.phones.get(user_id)

    async def get_phone_last4(self, user_ids: Sequence[UUID]) -> dict[UUID, str | None]:
        return {
            user_id: (self.phones[user_id][-4:] if user_id in self.phones else None)
            for user_id in user_ids
        }


class OpenMattersFake:
    def __init__(self, *case_ids: UUID) -> None:
        self.case_ids = case_ids

    async def get_open_matters(self, user_id: UUID) -> tuple[OpenMatter, ...]:
        return tuple(OpenMatter(case_id, "reports", "case", ()) for case_id in self.case_ids)


@dataclass
class AdminAgeReviewRepositoryFake:
    """In-memory `AdminAgeReviewRepository`; `ended_flags` records `end_flag` calls."""

    reviews: dict[UUID, AdminAgeReviewRecord] = field(default_factory=dict)
    ended_flags: list[tuple[UUID, datetime]] = field(default_factory=list)
    locked: list[UUID] = field(default_factory=list)

    async def list_age_reviews(
        self,
        status: AgeReviewStatus | None,
        *,
        offset: int,
        limit: int,
        sort_key: str,
        sorting_method: SortingMethod,
    ) -> tuple[Sequence[AdminAgeReviewRecord], int]:
        rows = [r for r in self.reviews.values() if status is None or r.status is status]
        return rows[offset : offset + limit], len(rows)

    async def lock_age_review(self, review_id: UUID) -> AdminAgeReviewRecord | None:
        self.locked.append(review_id)
        return self.reviews.get(review_id)

    async def decide_age_review(self, review_id: UUID, decision: AgeReviewDecision) -> None:
        self.reviews[review_id] = replace(
            self.reviews[review_id],
            status=decision.status,
            decided_at=decision.decided_at,
            decided_by=decision.decided_by,
            decision_note=decision.note,
        )

    async def end_flag(self, flag_id: UUID, now: datetime) -> None:
        self.ended_flags.append((flag_id, now))


def make_age_review(status: AgeReviewStatus = AgeReviewStatus.OPEN) -> AdminAgeReviewRecord:
    return AdminAgeReviewRecord(
        id=uuid4(),
        flag_id=uuid4(),
        status=status,
        first_date_of_birth=date(2012, 5, 1),
        attempted_date_of_birth=date(1990, 5, 1),
        flagged_until=NOW + timedelta(days=20),
        created_at=NOW - timedelta(days=1),
        decided_at=None,
        decided_by=None,
        decision_note=None,
    )


@dataclass
class LegalHoldRepositoryFake:
    """In-memory `LegalHoldRepository`."""

    holds: dict[UUID, AdminLegalHoldRecord] = field(default_factory=dict)
    inserted: list[Any] = field(default_factory=list)
    released: list[tuple[UUID, UUID, datetime]] = field(default_factory=list)

    async def insert_legal_hold(self, user_id: UUID, hold: Any) -> AdminLegalHoldRecord:
        self.inserted.append(hold)
        record = AdminLegalHoldRecord(
            id=uuid4(),
            user_id=user_id,
            reason=hold.reason,
            case_id=hold.case_id,
            placed_by=hold.placed_by,
            placed_at=hold.placed_at,
            released_at=None,
            released_by=None,
        )
        self.holds[record.id] = record
        return record

    async def lock_legal_hold(self, user_id: UUID, hold_id: UUID) -> AdminLegalHoldRecord | None:
        hold = self.holds.get(hold_id)
        return hold if hold is not None and hold.user_id == user_id else None

    async def release_legal_hold(self, hold_id: UUID, released_by: UUID, now: datetime) -> None:
        self.released.append((hold_id, released_by, now))


def make_hold(
    user_id: UUID, *, released: bool = False, placed_by: UUID | None = None
) -> AdminLegalHoldRecord:
    return AdminLegalHoldRecord(
        id=uuid4(),
        user_id=user_id,
        reason="Authority request 17",
        case_id=None,
        placed_by=placed_by or uuid4(),
        placed_at=NOW - timedelta(days=3),
        released_at=NOW - timedelta(days=1) if released else None,
        released_by=uuid4() if released else None,
    )
