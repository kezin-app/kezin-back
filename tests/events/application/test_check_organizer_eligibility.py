import asyncio
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from app.common.contracts.eligibility import OrganizerEligibility
from app.common.contracts.moderation_restrictions import ActiveRestriction
from app.modules.events.application.operations.check_organizer_eligibility_operation import (
    check_organizer_eligibility,
)
from app.modules.events.domain.enums import EventType
from app.modules.events.domain.exceptions import OrganizingRestrictedError


class _Eligibility:
    async def get_eligibility(self, user_id: UUID) -> OrganizerEligibility:
        return OrganizerEligibility("active", True, True)


class _Restrictions:
    def __init__(self, restriction: ActiveRestriction) -> None:
        self._restriction = restriction

    async def get_active_restriction(self, user_id: UUID, kind: str) -> ActiveRestriction:
        return self._restriction


def test_an_organizing_restriction_names_the_decision_to_appeal_not_its_case() -> None:
    ends_at = datetime(2026, 12, 22, tzinfo=UTC)
    restriction = ActiveRestriction(
        kind="no_public_event_creation", action_id=uuid4(), case_id=uuid4(), ends_at=ends_at
    )

    with pytest.raises(OrganizingRestrictedError) as refused:
        asyncio.run(
            check_organizer_eligibility(
                uuid4(),
                EventType.PUBLIC,
                eligibility=_Eligibility(),
                restrictions=_Restrictions(restriction),
            )
        )

    assert refused.value.details["appeal_case_id"] == restriction.action_id
