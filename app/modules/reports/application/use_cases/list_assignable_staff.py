from app.common.contracts.accounts import AccountReader
from app.common.contracts.people import PersonReader
from app.common.contracts.staff_credentials import StaffCredentialReader
from app.modules.reports.application.dto import AdminAssignableStaffDto
from app.modules.reports.domain.rules.assignable_staff import ASSIGNABLE_ROLES, is_assignable


class ListAssignableStaffUseCase:
    """`admin_reports_list_assignable_staff` (reports.admin.yaml; BRQ-13 4.7 case.assignee, S1).

    Roles: super_admin, admin, moderator. The enabled staff accounts `admin_reports_assign_case`
    accepts as assignee (same rule: `is_assignable`), sorted by display name. Reads only.
    """

    def __init__(
        self,
        accounts: AccountReader,
        credentials: StaffCredentialReader,
        people: PersonReader,
    ) -> None:
        self._accounts = accounts
        self._credentials = credentials
        self._people = people

    async def execute(self) -> tuple[AdminAssignableStaffDto, ...]:
        staff_ids = await self._accounts.list_staff_user_ids(
            sorted(ASSIGNABLE_ROLES)  # type: ignore[arg-type]
        )
        if not staff_ids:
            return ()
        summaries = await self._accounts.get_account_summaries(staff_ids)
        states = await self._credentials.get_staff_accounts(staff_ids)
        names = await self._people.get_person_refs(staff_ids)
        items = [
            AdminAssignableStaffDto(
                staff_id=staff_id,
                display_name=names[staff_id].display_name if staff_id in names else "",
                role=summary.role,
            )
            for staff_id, summary in summaries.items()
            if is_assignable(
                summary.role,
                summary.status,
                states[staff_id].account_state if staff_id in states else None,
            )
        ]
        items.sort(key=lambda item: (item.display_name.casefold(), str(item.staff_id)))
        return tuple(items)
