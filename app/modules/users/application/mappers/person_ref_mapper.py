"""INTERIM (epic 2): the template `users` row and its optional profile as the contract
`PersonRefValue` (auth-design.md, user decision 2026-11-25). The users epic replaces it."""

from uuid import UUID

from app.common.contracts.accounts import AccountStatus
from app.common.contracts.people import PersonRefValue
from app.modules.users.application.mappers.account_summary_mapper import STATUS_FROM_TEMPLATE

_DELETED_STATUSES: frozenset[AccountStatus] = frozenset({"deletion_requested", "deleted"})


def person_ref_from_template(user_id: UUID, status: str, full_name: str | None) -> PersonRefValue:
    """Maps a template `users` row and its optional profile to the contract person reference.

    A template user without a profile has no name yet; its display name is empty.
    """
    return PersonRefValue(
        user_id=user_id,
        display_name=full_name or "",
        avatar=None,
        is_deleted=STATUS_FROM_TEMPLATE[status] in _DELETED_STATUSES,
        is_commercial=False,
    )
