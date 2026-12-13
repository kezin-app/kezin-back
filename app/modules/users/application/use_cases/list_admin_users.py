from uuid import UUID

from app.common.admin.audit import AdminAuditContext, audit_access
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.contracts.identity import IdentityReader
from app.common.contracts.media import MediaReader
from app.common.exceptions.base import ForbiddenError
from app.common.pagination.exceptions import InvalidSortKeyError
from app.modules.users.application.dto import (
    AdminUserListItemDto,
    AdminUserPageDto,
    AdminUserSearchQuery,
)
from app.modules.users.domain.entities import AdminUserSearch
from app.modules.users.domain.interfaces.repositories import AdminUserRepository
from app.modules.users.domain.rules.admin_user_search import (
    LIST_SORT_KEYS,
    ResolvedSearch,
    SearchMode,
    resolve_search,
)

_EMPTY_PAGE = AdminUserPageDto(items=(), total_items=0)


class ListAdminUsersUseCase:
    """`admin_users_list_users` (users.admin.yaml; BRQ-13 S3 step 1, R7, R11).

    Roles: all four staff roles; `role_kind = staff` only for `super_admin`. The text is read
    by `search_by` (`auto` picks by its shape): a phone through `IdentityReader`, a display
    name by trigram match, a user id exactly, an event id as the Organizer plus the joined
    participants. Under `auto` a UUID that no user has is read as an event id. A text that does not fit its mode is `SEARCH_QUERY_INVALID`. The list shows
    the last 4 digits of the phone for every role. A search is not a profile view and writes
    no access entry, except a phone search, which writes one with the masked number (Decision
    D-11; also as its reason, the text the access log shows) before it reads. The request, the sort key and the role are checked before that
    entry. Reads only.
    """

    def __init__(
        self,
        users: AdminUserRepository,
        identities: IdentityReader,
        media: MediaReader,
        events: EventReader,
        memberships: EventMembershipReader,
        audit: AdminAuditContext,
    ) -> None:
        self._users = users
        self._identities = identities
        self._media = media
        self._events = events
        self._memberships = memberships
        self._audit = audit

    async def execute(
        self, principal: StaffPrincipal, query: AdminUserSearchQuery
    ) -> AdminUserPageDto:
        if query.staff and principal.role is not StaffRole.SUPER_ADMIN:
            raise ForbiddenError()
        if query.sort_key not in LIST_SORT_KEYS:
            raise InvalidSortKeyError(query.sort_key, list(LIST_SORT_KEYS))
        resolved = None if query.query is None else resolve_search(query.query, query.search_by)
        search = await self._search_filters(principal, query, resolved)
        if search is None:
            return _EMPTY_PAGE
        rows, total = await self._users.search_users(
            search,
            offset=query.offset,
            limit=query.limit,
            sort_key=query.sort_key,
            sorting_method=query.sorting_method,
        )
        if not rows:
            return AdminUserPageDto(items=(), total_items=total)
        user_ids = [row.user_id for row in rows]
        media_ids = [row.avatar_media_id for row in rows if row.avatar_media_id is not None]
        phone_last4 = await self._identities.get_phone_last4(user_ids)
        images = await self._media.get_images(media_ids) if media_ids else {}
        return AdminUserPageDto(
            items=tuple(
                AdminUserListItemDto(
                    user_id=row.user_id,
                    display_name=row.display_name,
                    avatar=None if row.avatar_media_id is None else images.get(row.avatar_media_id),
                    phone_last4=phone_last4.get(row.user_id),
                    status=row.status,
                    role=row.role,
                    created_at=row.created_at,
                )
                for row in rows
            ),
            total_items=total,
        )

    async def _search_filters(
        self,
        principal: StaffPrincipal,
        query: AdminUserSearchQuery,
        resolved: ResolvedSearch | None,
    ) -> AdminUserSearch | None:
        """The filters of the list, or `None` when the text can match nobody."""
        base = AdminUserSearch(statuses=query.statuses, staff=query.staff)
        if resolved is None:
            return base
        if resolved.mode is SearchMode.DISPLAY_NAME:
            return AdminUserSearch(
                display_name=resolved.text, statuses=query.statuses, staff=query.staff
            )
        user_ids = await self._matching_user_ids(principal, resolved)
        if not user_ids:
            return None
        return AdminUserSearch(user_ids=user_ids, statuses=query.statuses, staff=query.staff)

    async def _matching_user_ids(
        self, principal: StaffPrincipal, resolved: ResolvedSearch
    ) -> tuple[UUID, ...]:
        if resolved.mode is SearchMode.PHONE:
            masked_phone = f"***{resolved.text[-4:]}"
            await audit_access(
                self._audit,
                principal,
                access_kind="phone_search",
                object_type="user",
                object_id=None,
                reason=masked_phone,
                details={"masked_phone": masked_phone},
            )
            found = await self._identities.find_user_id_by_phone(resolved.text)
            return () if found is None else (found,)
        if resolved.identifier is None:
            return ()
        if resolved.mode is SearchMode.USER_ID and not (
            resolved.or_event and await self._users.get_user_record(resolved.identifier) is None
        ):
            return (resolved.identifier,)
        event = await self._events.get_event(resolved.identifier)
        if event is None:
            return ()
        joined = await self._memberships.list_joined_user_ids(resolved.identifier)
        return tuple(dict.fromkeys((event.organizer_id, *joined)))
