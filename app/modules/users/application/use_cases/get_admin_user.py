from collections.abc import Mapping
from uuid import UUID

from app.common.admin.audit import AdminAuditContext, audit_access
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.contracts.attendance_stats import AttendanceStatsReader
from app.common.contracts.catalogs import CatalogReader
from app.common.contracts.identity import IdentityReader
from app.common.contracts.media import MediaReader
from app.common.contracts.open_matters import OpenMattersReader
from app.common.contracts.organizer_event_stats import OrganizerEventStatsReader
from app.common.contracts.reliability import ReliabilityReader
from app.common.exceptions.base import ForbiddenError, InvalidDependencyStateError
from app.modules.users.application.dto import (
    AdminLegalHoldDto,
    AdminUserProfileDto,
    AdminUserStatsDto,
)
from app.modules.users.domain.entities import AdminUserRecord, StaffRef
from app.modules.users.domain.enums import UserRole
from app.modules.users.domain.exceptions import AdminCaseLinkInvalidError, UserNotFoundError
from app.modules.users.domain.interfaces.repositories import (
    AdminUserRepository,
    ConsentRepository,
)

FULL_VIEW = "full"
CASE_LINKED_VIEW = "case_linked"
BASIC_VIEW = "basic"

_FULL_VIEW_ROLES = frozenset({StaffRole.SUPER_ADMIN, StaffRole.ADMIN})


class GetAdminUserUseCase:
    """`admin_users_get_user` (users.admin.yaml; BRQ-13 S3 step 2, R7, R11, AC8; DEC-C11).

    The view follows the role: `admin` and `super_admin` get `full` (full phone, consents);
    a `moderator` with a `case_id` gets `case_linked` (masked phone, consents); a `moderator`
    without one and `support` get `basic` (masked phone, no consents). A `case_id` must appear
    in the user's open matters (`OpenMattersReader`), for any role; otherwise the answer is
    `ADMIN_CASE_LINK_INVALID` before any profile data is read, and the access entry is written
    without the case. The access entry of every call is written first, in its own committed
    unit of work (DEC-C12), so it exists when the read then fails (an unknown user, a failing
    port). A staff profile is for `super_admin` only. Reads only; no lock.
    """

    def __init__(
        self,
        users: AdminUserRepository,
        consents: ConsentRepository,
        identities: IdentityReader,
        catalogs: CatalogReader,
        media: MediaReader,
        organizer_stats: OrganizerEventStatsReader,
        attendance_stats: AttendanceStatsReader,
        reliabilities: ReliabilityReader,
        open_matters: OpenMattersReader,
        audit: AdminAuditContext,
    ) -> None:
        self._users = users
        self._consents = consents
        self._identities = identities
        self._catalogs = catalogs
        self._media = media
        self._organizer_stats = organizer_stats
        self._attendance_stats = attendance_stats
        self._reliabilities = reliabilities
        self._open_matters = open_matters
        self._audit = audit

    async def execute(
        self,
        principal: StaffPrincipal,
        user_id: UUID,
        *,
        access_reason: str,
        case_id: UUID | None,
        language: str,
    ) -> AdminUserProfileDto:
        is_case_linked = case_id is not None and await self._is_linked(user_id, case_id)
        await audit_access(
            self._audit,
            principal,
            access_kind="profile_view",
            object_type="user",
            object_id=user_id,
            reason=access_reason,
            case_id=case_id if is_case_linked else None,
            details={} if case_id is None or is_case_linked else {"case_link": "invalid"},
        )
        if case_id is not None and not is_case_linked:
            raise AdminCaseLinkInvalidError()
        record = await self._users.get_user_record(user_id)
        if record is None:
            raise UserNotFoundError()
        if record.role is not UserRole.USER and principal.role is not StaffRole.SUPER_ADMIN:
            raise ForbiddenError()
        view = _view_of(principal.role, is_case_linked)
        return await self._compose(record, view, case_id if is_case_linked else None, language)

    async def _is_linked(self, user_id: UUID, case_id: UUID) -> bool:
        matters = await self._open_matters.get_open_matters(user_id)
        return any(matter.case_id == case_id for matter in matters)

    async def _compose(
        self, record: AdminUserRecord, view: str, linked_case_id: UUID | None, language: str
    ) -> AdminUserProfileDto:
        user_id = record.user_id
        city = None
        if record.city_id is not None:
            city = (await self._catalogs.get_cities([record.city_id], language)).get(record.city_id)
            if city is None:
                raise InvalidDependencyStateError("catalogs")
        media_ids = [
            media_id
            for media_id in (record.avatar_media_id, record.cover_media_id)
            if media_id is not None
        ]
        images = await self._media.get_images(media_ids) if media_ids else {}
        sign_in_methods = await self._identities.get_sign_in_methods(user_id)
        phone_status = (await self._identities.get_phone_status([user_id])).get(user_id)
        stats = await self._stats(user_id)
        holds = await self._legal_holds(user_id)
        phone = await self._identities.get_phone(user_id) if view == FULL_VIEW else None
        phone_last4 = (
            None
            if view == FULL_VIEW
            else (await self._identities.get_phone_last4([user_id])).get(user_id)
        )
        consents = (
            None
            if view == BASIC_VIEW
            else tuple(await self._consents.list_consent_records(user_id))
        )
        return AdminUserProfileDto(
            view=view,
            user_id=user_id,
            display_name=record.display_name,
            avatar=None if record.avatar_media_id is None else images.get(record.avatar_media_id),
            cover=None if record.cover_media_id is None else images.get(record.cover_media_id),
            role=record.role,
            status=record.status,
            status_until=record.status_until,
            status_reason_code=record.status_reason_code,
            status_case_id=record.status_case_id,
            city=city,
            interface_language=record.interface_language,
            is_commercial=record.is_commercial,
            commercial_set_by=record.commercial_set_by,
            sign_in_methods=tuple(sign_in_methods),
            phone_verified=phone_status is not None and phone_status.phone_verified,
            deletion_due_on=record.deletion_due_on,
            created_at=record.created_at,
            stats=stats,
            legal_holds=holds,
            phone=phone,
            phone_last4=phone_last4,
            consents=consents,
            linked_case_id=linked_case_id if view == CASE_LINKED_VIEW else None,
        )

    async def _stats(self, user_id: UUID) -> AdminUserStatsDto:
        organizer = (await self._organizer_stats.get_stats([user_id])).get(user_id)
        if organizer is None:
            raise InvalidDependencyStateError("events")
        attendance = (await self._attendance_stats.get_profile_stats([user_id])).get(user_id)
        if attendance is None:
            raise InvalidDependencyStateError("attendances")
        reliability = await self._reliabilities.get_own_reliability(user_id)
        return AdminUserStatsDto(
            events_created=organizer.events_created,
            events_held=organizer.events_held,
            events_attended=attendance.events_attended,
            cancellations_90d=organizer.cancellations_90d,
            attendance_rate_percent=attendance.attendance_rate_percent,
            reliability_percent=reliability.reliability_percent,
            reliability_confirmations_counted=reliability.counted_confirmations,
            reliability_restricted=reliability.restriction is not None
            and reliability.restriction.active,
        )

    async def _legal_holds(self, user_id: UUID) -> tuple[AdminLegalHoldDto, ...]:
        holds = await self._users.list_legal_holds(user_id)
        staff_ids = {hold.placed_by for hold in holds} | {
            hold.released_by for hold in holds if hold.released_by is not None
        }
        refs = await self._users.get_staff_refs(staff_ids)
        return tuple(
            AdminLegalHoldDto(
                hold_id=hold.id,
                user_id=hold.user_id,
                reason=hold.reason,
                case_id=hold.case_id,
                placed_by=_ref(refs, hold.placed_by),
                placed_at=hold.placed_at,
                released_at=hold.released_at,
                released_by=None if hold.released_by is None else _ref(refs, hold.released_by),
            )
            for hold in holds
        )


def _ref(refs: Mapping[UUID, StaffRef], user_id: UUID) -> StaffRef:
    found = refs.get(user_id)
    if found is None:
        raise InvalidDependencyStateError("users")
    return found


def _view_of(role: StaffRole, is_case_linked: bool) -> str:
    if role in _FULL_VIEW_ROLES:
        return FULL_VIEW
    if role is StaffRole.MODERATOR and is_case_linked:
        return CASE_LINKED_VIEW
    return BASIC_VIEW
