from collections.abc import Collection
from datetime import datetime

from app.common.contracts.accounts import AccountReader
from app.common.contracts.people import PersonReader
from app.modules.reports.application.dto import AdminActionDto
from app.modules.reports.application.mappers.admin_action_mapper import admin_action_dtos
from app.modules.reports.application.mappers.staff_ref_mapper import staff_refs
from app.modules.reports.domain.entities import AdminActionRecord


async def load_admin_action_dtos(
    records: Collection[AdminActionRecord],
    *,
    people: PersonReader,
    accounts: AccountReader,
    now: datetime,
) -> tuple[AdminActionDto, ...]:
    """Staff views of actions: the acting staff member, the subject and the derived status. An
    unknown staff member or subject is left out."""
    staff_ids = {record.actor_staff_id for record in records if record.actor_staff_id}
    subject_ids = {record.subject_user_id for record in records if record.subject_user_id}
    refs = await people.get_person_refs(staff_ids | subject_ids) if staff_ids | subject_ids else {}
    summaries = await accounts.get_account_summaries(staff_ids) if staff_ids else {}
    return admin_action_dtos(records, staff_refs(staff_ids, refs, summaries), refs, now)
