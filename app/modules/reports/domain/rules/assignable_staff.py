"""Who a case can be assigned to (BRQ-13 4.7 case.assignee, S1).

One rule for `admin_reports_assign_case` (the assignee check) and
`admin_reports_list_assignable_staff` (the list), so the two never disagree.
"""

ASSIGNABLE_ROLES = frozenset({"moderator", "admin", "super_admin"})
DISABLED_ACCOUNT_STATE = "disabled"


def is_assignable(role: str, status: str, account_state: str | None) -> bool:
    """An active account with an assignable role whose staff credentials are not disabled.
    `account_state` is the staff credential state, `None` when no credentials exist."""
    return (
        role in ASSIGNABLE_ROLES and status == "active" and account_state != DISABLED_ACCOUNT_STATE
    )
