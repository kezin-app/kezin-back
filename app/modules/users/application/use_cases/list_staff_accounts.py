from app.common.contracts.staff_credentials import StaffCredentialReader
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import SortingMethod
from app.modules.users.application.dto import AdminStaffAccountDto, AdminStaffAccountPageDto
from app.modules.users.application.mappers.admin_staff_account_mapper import admin_staff_account
from app.modules.users.domain.interfaces.repositories import StaffAccountRepository
from app.modules.users.domain.rules.staff_accounts import LIST_SORT_KEYS


class ListStaffAccountsUseCase:
    """`admin_users_list_staff_accounts` (users.admin.yaml; BRQ-13 4.2, 4.3, 4.7 staffAccount,
    R11).

    Roles: super_admin. The staff rows (role is not `user`) joined with the account state auth
    derives; a staff row without credentials is not listed (it has no e-mail). Staff accounts are
    few (tens), so the rows are sorted and paged here: the last sign-in lives in auth. Sort
    keys: `created_at`, `role` (by name), `last_sign_in_at` (never-signed-in accounts last in
    both directions), then the id in the same direction; any other key is INVALID_SORT_KEY.
    Reads only.
    """

    def __init__(
        self, accounts: StaffAccountRepository, credentials: StaffCredentialReader
    ) -> None:
        self._accounts = accounts
        self._credentials = credentials

    async def execute(
        self, *, offset: int, limit: int, sort_key: str, sorting_method: SortingMethod
    ) -> AdminStaffAccountPageDto:
        if sort_key not in LIST_SORT_KEYS:
            raise InvalidSortKeyError(sort_key, list(LIST_SORT_KEYS))
        rows = await self._accounts.list_staff_rows()
        states = await self._credentials.get_staff_accounts([row.user_id for row in rows])
        listed = [
            admin_staff_account(row, states[row.user_id]) for row in rows if row.user_id in states
        ]
        ordered = _sorted(listed, sort_key, sorting_method is SortingMethod.DESC)
        return AdminStaffAccountPageDto(
            items=tuple(ordered[offset : offset + limit]), total_items=len(ordered)
        )


def _sorted(
    accounts: list[AdminStaffAccountDto], sort_key: str, descending: bool
) -> list[AdminStaffAccountDto]:
    by_id = sorted(accounts, key=lambda account: account.user_id, reverse=descending)
    if sort_key == "created_at":
        return sorted(by_id, key=lambda account: account.created_at, reverse=descending)
    if sort_key == "role":
        return sorted(by_id, key=lambda account: account.role.value, reverse=descending)
    signed_in = [account for account in by_id if account.last_sign_in_at is not None]
    never = [account for account in by_id if account.last_sign_in_at is None]
    signed_in.sort(
        key=lambda account: account.last_sign_in_at,  # type: ignore[arg-type,return-value]
        reverse=descending,
    )
    return signed_in + never
