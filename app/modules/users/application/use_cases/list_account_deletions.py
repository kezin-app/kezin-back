from app.common.clock import Clock, utc_now
from app.common.contracts.working_days import WorkingDayCalendarReader
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import SortingMethod
from app.modules.users.application.dto import AdminAccountDeletionPageDto
from app.modules.users.application.mappers.admin_data_subject_request_mapper import (
    admin_account_deletion,
)
from app.modules.users.domain.enums import DeletionStatus
from app.modules.users.domain.interfaces.repositories import (
    AdminDeletionRepository,
    AdminUserRepository,
)
from app.modules.users.domain.rules.age import almaty_date
from app.modules.users.domain.rules.erasure import DUE_SOON_WORKING_DAYS, is_due_soon

LIST_SORT_KEYS = ("due_on", "requested_at")


class ListAccountDeletionsUseCase:
    """`admin_users_list_account_deletions` (users.admin.yaml; BRQ-13 S3 step 3, R8, A11, 4.6;
    DEC-C8).

    Roles: super_admin, admin, support (read-only). Every deletion job, whoever started it, with
    its status, due date and held scopes. `due_soon` is true for a job that is not `completed`
    and whose `due_on` is within 2 working days (`WorkingDayCalendarReader`, one clock read); the
    filter keeps those jobs (`true`) or the others (`false`). A held scope that names a legal
    hold shows that hold's scope label, reason and case; an open matter shows `case:<id>` and the
    case. `executed_by` is the staff member who executed the data-subject request. Sort keys:
    `due_on` (default), `requested_at`; any other is INVALID_SORT_KEY. Reads only.
    """

    def __init__(
        self,
        deletions: AdminDeletionRepository,
        users: AdminUserRepository,
        working_days: WorkingDayCalendarReader,
        clock: Clock = utc_now,
    ) -> None:
        self._deletions = deletions
        self._users = users
        self._working_days = working_days
        self._clock = clock

    async def execute(
        self,
        *,
        status: DeletionStatus | None,
        due_soon: bool | None,
        offset: int,
        limit: int,
        sort_key: str,
        sorting_method: SortingMethod,
    ) -> AdminAccountDeletionPageDto:
        if sort_key not in LIST_SORT_KEYS:
            raise InvalidSortKeyError(sort_key, list(LIST_SORT_KEYS))
        horizon = almaty_date(
            await self._working_days.add_working_days(self._clock(), DUE_SOON_WORKING_DAYS)
        )
        rows, total = await self._deletions.list_deletions(
            status=status,
            due_soon=due_soon,
            due_soon_until=horizon,
            offset=offset,
            limit=limit,
            sort_key=sort_key,
            sorting_method=sorting_method,
        )
        labels = await self._deletions.get_hold_labels(
            {scope.hold_id for row in rows for scope in row.held_scopes}
        )
        staff = await self._users.get_staff_refs(
            {row.actor_id for row in rows if row.actor_id is not None}
        )
        return AdminAccountDeletionPageDto(
            items=tuple(
                admin_account_deletion(
                    row, due_soon=is_due_soon(row.due_on, horizon), labels=labels, staff=staff
                )
                for row in rows
            ),
            total_items=total,
        )
