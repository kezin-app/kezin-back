"""The join rule evaluator: the only place the join rules live (adversary F10).

`participations_join_event`, `participations_join_waitlist`,
`EventMembershipReader.get_join_availability` and `ScannerJoinService.check` all call
`evaluate_join`, so the card, the page and the join can never disagree. The rules run in the
contract's order: state and joinable flag, started, own event, account preconditions (join only),
policy and the approval-only projection, age and gender restriction, seats, organizer block,
Private join right (`participations.md` §1).
"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from app.common.contracts.eligibility import ParticipantEligibility
from app.common.contracts.event_facts import EventFacts
from app.modules.participations.domain.entities import EventCounter

PUBLISHED = "published"
PRIVATE = "private"
APPROVAL = "approval"
SUSPENDED_STATUSES = frozenset({"suspended", "banned"})


class JoinRefusal(StrEnum):
    NOT_JOINABLE = "not_joinable"
    STARTED = "started"
    ORGANIZER = "organizer"
    ACCOUNT_SUSPENDED = "account_suspended"
    PHONE_VERIFICATION_REQUIRED = "phone_verification_required"
    RISK_ACKNOWLEDGMENT_REQUIRED = "risk_acknowledgment_required"
    RESTRICTION_NOT_MET = "restriction_not_met"
    GENDER_NOT_DECLARED = "gender_not_declared"
    BLOCKED_BY_ORGANIZER = "blocked_by_organizer"
    JOIN_RIGHT_REQUIRED = "join_right_required"


class JoinMode(StrEnum):
    INSTANT = "instant"  # Open event: going when a seat is free
    REQUEST = "request"  # Approval event, or an Open event under the restriction (BRQ-05 A3)


@dataclass(frozen=True)
class JoinFacts:
    event: EventFacts
    counter: EventCounter | None  # none before the first publication: not joinable
    viewer_id: UUID
    now: datetime
    eligibility: ParticipantEligibility | None  # None: the account preconditions are not checked
    restricted: bool
    blocked_by_organizer: bool
    has_join_right: bool


@dataclass(frozen=True)
class JoinVerdict:
    refusal: JoinRefusal | None
    mode: JoinMode
    full: bool

    @property
    def allowed(self) -> bool:
        return self.refusal is None


def join_mode(event: EventFacts, *, restricted: bool) -> JoinMode:
    if event.join_policy == APPROVAL or restricted:
        return JoinMode.REQUEST
    return JoinMode.INSTANT


def _restriction_refusal(facts: JoinFacts) -> JoinRefusal | None:
    restriction = facts.event.restriction
    if restriction is None or facts.eligibility is None:
        return None
    age = facts.eligibility.age_years
    if restriction.age_min is not None and age < restriction.age_min:
        return JoinRefusal.RESTRICTION_NOT_MET
    if restriction.age_max is not None and age > restriction.age_max:
        return JoinRefusal.RESTRICTION_NOT_MET
    if restriction.gender is not None:
        if facts.eligibility.gender is None:
            return JoinRefusal.GENDER_NOT_DECLARED
        if facts.eligibility.gender != restriction.gender:
            return JoinRefusal.RESTRICTION_NOT_MET
    return None


def _precondition_refusal(eligibility: ParticipantEligibility) -> JoinRefusal | None:
    if eligibility.account_status in SUSPENDED_STATUSES:
        return JoinRefusal.ACCOUNT_SUSPENDED
    if not eligibility.phone_verified:
        return JoinRefusal.PHONE_VERIFICATION_REQUIRED
    if not eligibility.participant_acknowledgment_accepted:
        return JoinRefusal.RISK_ACKNOWLEDGMENT_REQUIRED
    return None


def evaluate_join(facts: JoinFacts, *, check_preconditions: bool = True) -> JoinVerdict:
    """The first refusal in contract order, or the join mode and whether the seats are taken.

    `check_preconditions=False` skips the account preconditions (phone, acknowledgment, status):
    the Join button is still shown and the join itself asks for them.
    """
    event, counter = facts.event, facts.counter
    mode = join_mode(event, restricted=facts.restricted)
    full = counter is not None and counter.is_full

    def refused(refusal: JoinRefusal) -> JoinVerdict:
        return JoinVerdict(refusal=refusal, mode=mode, full=full)

    if event.state != PUBLISHED or counter is None or not counter.joinable:
        return refused(JoinRefusal.NOT_JOINABLE)
    if facts.now >= counter.start_at:
        return refused(JoinRefusal.STARTED)
    if event.organizer_id == facts.viewer_id:
        return refused(JoinRefusal.ORGANIZER)
    if check_preconditions and facts.eligibility is not None:
        precondition = _precondition_refusal(facts.eligibility)
        if precondition is not None:
            return refused(precondition)
    restriction = _restriction_refusal(facts)
    if restriction is not None:
        return refused(restriction)
    if facts.blocked_by_organizer:
        return refused(JoinRefusal.BLOCKED_BY_ORGANIZER)
    if event.type == PRIVATE and not facts.has_join_right:
        return refused(JoinRefusal.JOIN_RIGHT_REQUIRED)
    return JoinVerdict(refusal=None, mode=mode, full=full)
