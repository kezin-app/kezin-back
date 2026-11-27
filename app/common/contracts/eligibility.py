"""Eligibility ports. Owner: users.

- `OrganizerEligibilityReader`. Consumer: events, for the publish preconditions
  PHONE_VERIFICATION_REQUIRED and ORGANIZER_ACKNOWLEDGMENT_REQUIRED (BRQ-04 R1, 4.3; BRQ-01 R6,
  S6).
- `ParticipantEligibilityReader`. Consumer: participations, for the join preconditions
  (RISK_ACKNOWLEDGMENT_REQUIRED among them) and the age and gender restrictions (BRQ-05 4.3, A2,
  R1; Decision Q-GENDER).
"""

from dataclasses import dataclass
from datetime import date
from typing import Literal, Protocol
from uuid import UUID


@dataclass(frozen=True)
class OrganizerEligibility:
    account_status: str
    phone_verified: bool
    organizer_acknowledgment_accepted: bool  # current version (BRQ-01 A22)


class OrganizerEligibilityReader(Protocol):
    async def get_eligibility(self, user_id: UUID) -> OrganizerEligibility: ...


@dataclass(frozen=True)
class ParticipantEligibility:
    account_status: str
    phone_verified: bool
    participant_acknowledgment_accepted: bool
    age_years: int  # on the given date; the date of birth never leaves users
    gender: Literal["female", "male"] | None  # Decision Q-GENDER (DECISIONS.md)


class ParticipantEligibilityReader(Protocol):
    async def get_eligibility(self, user_id: UUID, on: date) -> ParticipantEligibility: ...
