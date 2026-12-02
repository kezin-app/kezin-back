"""The staff account view: a users row and the account state of auth (users.admin.yaml
`AdminStaffAccount`)."""

from app.common.contracts.staff_credentials import StaffAccountState
from app.modules.users.application.dto import AdminStaffAccountDto
from app.modules.users.domain.entities import StaffRow


def admin_staff_account(row: StaffRow, state: StaffAccountState) -> AdminStaffAccountDto:
    return AdminStaffAccountDto(
        user_id=row.user_id,
        display_name=row.display_name or "",
        email=state.email,
        role=row.role,
        is_emergency=state.is_emergency,
        account_state=state.account_state,
        last_sign_in_at=state.last_sign_in_at,
        created_at=row.created_at,
    )
