from collections.abc import Sequence

from app.common.contracts.accounts import AccountReader
from app.common.contracts.people import PersonReader
from app.common.exceptions.base import InvalidDependencyStateError
from app.modules.reports.application.dto import AdminStopWordDto, StaffRefDto
from app.modules.reports.application.mappers.staff_ref_mapper import staff_refs
from app.modules.reports.domain.entities import StopWordRecord
from app.modules.reports.domain.rules.stop_words import SYSTEM_SEED_STAFF_ID

# The "added by" of a seeded term. The contract requires a staff reference with a role.
_SYSTEM_SEED_REF = StaffRefDto(
    user_id=SYSTEM_SEED_STAFF_ID, display_name="Kezin", role="super_admin"
)


async def build_stop_word_views(
    people: PersonReader, accounts: AccountReader, words: Sequence[StopWordRecord]
) -> tuple[AdminStopWordDto, ...]:
    """Each term with the staff member who added it and the one who last changed it. A staff
    id users does not know is a broken dependency: staff accounts are never erased. A seeded
    term has no staff account behind it and is shown as added by Kezin."""
    ids = {
        staff_id
        for word in words
        for staff_id in (word.added_by_staff_id, word.updated_by_staff_id)
        if staff_id is not None and staff_id != SYSTEM_SEED_STAFF_ID
    }
    staff = (
        staff_refs(
            ids, await people.get_person_refs(ids), await accounts.get_account_summaries(ids)
        )
        if ids
        else {}
    )
    staff[SYSTEM_SEED_STAFF_ID] = _SYSTEM_SEED_REF
    views: list[AdminStopWordDto] = []
    for word in words:
        added_by = staff.get(word.added_by_staff_id)
        updated_by = (
            None if word.updated_by_staff_id is None else staff.get(word.updated_by_staff_id)
        )
        if added_by is None or (word.updated_by_staff_id is not None and updated_by is None):
            raise InvalidDependencyStateError("users")
        views.append(AdminStopWordDto(word, added_by, updated_by))
    return tuple(views)
