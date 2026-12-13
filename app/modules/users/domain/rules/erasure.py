"""Erasure of a deleted account (users.md §2.6, §2.7, §7; BRQ-02 S5.3, A8, A9; D-E3-7, D-E3-9).

Data under an active legal hold or an open matter stays until the hold ends: it is listed in
`held_scopes` of `users.user.deleted` v2, and the request ends as `partially_held`. Auth
objects are never held: sessions and identities are not complaint data, and keeping them would
keep the phone blocked.
"""

from collections.abc import Iterable, Sequence
from dataclasses import replace
from datetime import date
from typing import Final
from uuid import UUID

from app.common.contracts.open_matters import OpenMatter
from app.modules.users.domain.entities import HeldScope, LegalHold
from app.modules.users.domain.enums import DeletionStatus

NEVER_HELD_MODULE: Final = "auth"
# A request this close to its due date is reported to staff (users.md §7).
DUE_SOON_WORKING_DAYS: Final = 2


def build_held_scopes(
    legal_holds: Iterable[LegalHold], open_matters: Iterable[OpenMatter]
) -> tuple[HeldScope, ...]:
    """The legal holds first, then the open matters (`case_id` as `hold_id`), without any
    scope of module `auth`. One scope per hold, module and object type: a case whose target
    photo is also in its snapshot names it once. A scope without ids holds every object of
    its type."""
    scopes = [
        HeldScope(
            hold_id=hold.id,
            module=hold.held_module,
            object_type=hold.held_object_type,
            object_ids=tuple(hold.held_object_ids),
        )
        for hold in legal_holds
    ]
    scopes.extend(
        HeldScope(
            hold_id=matter.case_id,
            module=matter.module,
            object_type=matter.object_type,
            object_ids=tuple(matter.object_ids),
        )
        for matter in open_matters
    )
    return _merge_scopes(scope for scope in scopes if scope.module != NEVER_HELD_MODULE)


def _merge_scopes(scopes: Iterable[HeldScope]) -> tuple[HeldScope, ...]:
    merged: dict[tuple[UUID, str, str], HeldScope] = {}
    for scope in scopes:
        key = (scope.hold_id, scope.module, scope.object_type)
        known = merged.get(key)
        merged[key] = scope if known is None else replace(scope, object_ids=_union(known, scope))
    return tuple(merged.values())


def _union(first: HeldScope, second: HeldScope) -> tuple[UUID, ...]:
    if not first.object_ids or not second.object_ids:
        return ()
    return tuple(dict.fromkeys((*first.object_ids, *second.object_ids)))


def erasure_status(held_scopes: Sequence[HeldScope]) -> DeletionStatus:
    """`partially_held` while any scope remains, otherwise `completed`."""
    return DeletionStatus.PARTIALLY_HELD if held_scopes else DeletionStatus.COMPLETED


def is_due_soon(due_on: date, horizon: date) -> bool:
    """True when `due_on` is on or before `horizon`, the Asia/Almaty date
    `DUE_SOON_WORKING_DAYS` working days from now. An overdue request is due soon too."""
    return due_on <= horizon
