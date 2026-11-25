from uuid import UUID

from app.common.pagination.schemas import BaseListRequest
from app.common.pagination.utils import build_pagination_meta, pagination_offset
from app.modules.auth.application.clock import Clock, utc_now
from app.modules.auth.application.dto import SessionItemDto, SessionsPageDto
from app.modules.auth.domain.repositories import AuthRepository


class ListSessionsUseCase:
    """`auth_list_sessions` (auth.yaml; BRQ-01 A19; BRQ-10 N13). Allowed in a restricted
    session.

    Only the caller's active sessions (not revoked, not expired), the current one marked. Sort
    keys: `created_at`, `last_active_at`; any other is INVALID_SORT_KEY.
    """

    def __init__(self, auth_repository: AuthRepository, *, clock: Clock = utc_now) -> None:
        self._auth = auth_repository
        self._clock = clock

    async def execute(
        self, user_id: UUID, current_session_id: UUID, request: BaseListRequest
    ) -> SessionsPageDto:
        now = self._clock()
        rows = await self._auth.list_active_sessions(
            user_id,
            now=now,
            offset=pagination_offset(request),
            limit=request.limit,
            sort_key=request.sort_key,
            sorting_method=request.sorting_method,
        )
        total = await self._auth.count_active_sessions(user_id, now=now)
        return SessionsPageDto(
            items=[
                SessionItemDto.from_entity(row, current_session_id=current_session_id)
                for row in rows
            ],
            pagination=build_pagination_meta(
                page=request.page_number, limit=request.limit, total_items=total
            ),
        )
