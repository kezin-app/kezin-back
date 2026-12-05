from collections.abc import Collection, Mapping
from uuid import UUID

from app.common.contracts.accounts import AccountReader
from app.common.contracts.people import PersonReader
from app.modules.reports.application.dto import StaffRefDto
from app.modules.reports.application.mappers.staff_ref_mapper import staff_refs


async def load_staff_refs(
    people: PersonReader, accounts: AccountReader, staff_ids: Collection[UUID | None]
) -> Mapping[UUID, StaffRefDto]:
    """The name and role of each known staff member; an unknown id is left out. A deleted
    account shows no name."""
    ids = {staff_id for staff_id in staff_ids if staff_id is not None}
    if not ids:
        return {}
    refs = await people.get_person_refs(ids)
    summaries = await accounts.get_account_summaries(ids)
    return staff_refs(ids, refs, summaries)
