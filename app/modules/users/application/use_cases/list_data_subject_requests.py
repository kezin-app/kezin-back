from uuid import UUID

from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import SortingMethod
from app.modules.users.application.dto import AdminDataSubjectRequestPageDto
from app.modules.users.application.mappers.admin_data_subject_request_mapper import (
    admin_data_subject_request,
)
from app.modules.users.domain.exceptions import UserNotFoundError
from app.modules.users.domain.interfaces.repositories import (
    AdminUserRepository,
    DataSubjectRequestRepository,
)

LIST_SORT_KEYS = ("created_at", "due_on")


class ListDataSubjectRequestsUseCase:
    """`admin_users_list_data_subject_requests` (users.admin.yaml; BRQ-13 S3 step 3, R8).

    Roles: super_admin, admin, support (read-only). The user's requests with their verification
    state and the due date of the export or deletion each started. Sort keys: `created_at`
    (default), `due_on` (requests that started nothing last); any other is INVALID_SORT_KEY. An
    unknown user is `USER_NOT_FOUND`. The list is not an access entry: it shows no personal
    data of the person. Reads only.
    """

    def __init__(self, users: AdminUserRepository, requests: DataSubjectRequestRepository) -> None:
        self._users = users
        self._requests = requests

    async def execute(
        self,
        user_id: UUID,
        *,
        offset: int,
        limit: int,
        sort_key: str,
        sorting_method: SortingMethod,
    ) -> AdminDataSubjectRequestPageDto:
        if sort_key not in LIST_SORT_KEYS:
            raise InvalidSortKeyError(sort_key, list(LIST_SORT_KEYS))
        if await self._users.get_user_record(user_id) is None:
            raise UserNotFoundError()
        requests, total = await self._requests.list_requests(
            user_id,
            offset=offset,
            limit=limit,
            sort_key=sort_key,
            sorting_method=sorting_method,
        )
        staff = await self._users.get_staff_refs({request.created_by for request in requests})
        return AdminDataSubjectRequestPageDto(
            items=tuple(admin_data_subject_request(request, staff) for request in requests),
            total_items=total,
        )
