from collections.abc import Collection, Mapping
from uuid import UUID

from app.common.contracts.accounts import AccountSummary
from app.common.contracts.people import PersonRefValue
from app.modules.reports.application.dto import StaffRefDto


def staff_refs(
    ids: Collection[UUID],
    people: Mapping[UUID, PersonRefValue],
    summaries: Mapping[UUID, AccountSummary],
) -> dict[UUID, StaffRefDto]:
    """The name and role of each known staff member; an unknown id is left out. A deleted
    account shows no name."""
    return {
        staff_id: StaffRefDto(
            user_id=staff_id,
            display_name="" if people[staff_id].is_deleted else people[staff_id].display_name,
            role=summaries[staff_id].role,
        )
        for staff_id in ids
        if staff_id in people and staff_id in summaries
    }
