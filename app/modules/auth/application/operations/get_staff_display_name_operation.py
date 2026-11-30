import logging

from app.common.contracts.people import PersonReader
from app.modules.auth.domain.entities import StaffCredentials

logger = logging.getLogger(__name__)

_DISPLAY_NAME_MAX_LENGTH = 80


async def get_staff_display_name(people: PersonReader, credentials: StaffCredentials) -> str | None:
    """The name shown for a staff member (`AuthStaffIdentity.display_name`, 1 to 80 characters),
    or None when the person is unknown or erased, so the caller refuses the session. A blank name
    falls back to the e-mail."""
    refs = await people.get_person_refs([credentials.user_id])
    person = refs.get(credentials.user_id)
    if person is None or person.is_deleted:
        logger.warning("staff_person_unavailable user_id=%s", credentials.user_id)
        return None
    return (person.display_name.strip() or credentials.email)[:_DISPLAY_NAME_MAX_LENGTH]
