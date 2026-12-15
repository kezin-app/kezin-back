from uuid import UUID

from app.common.contracts.eligibility import OrganizerEligibilityReader
from app.common.contracts.moderation_restrictions import ModerationRestrictionReader
from app.modules.events.domain.enums import EventType
from app.modules.events.domain.exceptions import (
    OrganizerAcknowledgmentRequiredError,
    OrganizingRestrictedError,
    PhoneVerificationRequiredError,
)

NO_PUBLIC_EVENT_CREATION = "no_public_event_creation"


async def check_organizer_eligibility(
    organizer_id: UUID,
    event_type: EventType,
    *,
    eligibility: OrganizerEligibilityReader,
    restrictions: ModerationRestrictionReader,
) -> None:
    """The publish preconditions (BRQ-04 R1, 4.3, A24): a verified phone, the accepted Organizer
    Terms and, for a Public Event, no `no_public_event_creation` restriction."""
    status = await eligibility.get_eligibility(organizer_id)
    if not status.phone_verified:
        raise PhoneVerificationRequiredError
    if not status.organizer_acknowledgment_accepted:
        raise OrganizerAcknowledgmentRequiredError
    if event_type is not EventType.PUBLIC:
        return
    restriction = await restrictions.get_active_restriction(organizer_id, NO_PUBLIC_EVENT_CREATION)
    if restriction is not None:
        raise OrganizingRestrictedError(
            blocked_until=restriction.ends_at, appeal_case_id=restriction.action_id
        )
