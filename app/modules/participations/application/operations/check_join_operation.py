from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.blocks import BlockReader
from app.common.contracts.eligibility import ParticipantEligibilityReader
from app.common.contracts.event_facts import EventFacts
from app.common.contracts.event_join_rights import (
    EventJoinRightReader,
    JoinRight,
    PrivateLinkInvalid,
    PrivateLinkUseService,
)
from app.modules.participations.domain.entities import EventCounter
from app.modules.participations.domain.exceptions import (
    EventNotFoundError,
    JoinRefusedError,
    PrivateLinkInvalidError,
)
from app.modules.participations.domain.interfaces.repositories import ParticipationRepository
from app.modules.participations.domain.rules.join_rules import (
    PRIVATE,
    JoinFacts,
    JoinRefusal,
    JoinVerdict,
    evaluate_join,
)

_NO_RIGHT = JoinRight(granted=False, via=None)

# The contract code of each refusal of the join rules (`participations.yaml` join_event and
# join_waitlist).
REFUSAL_CODE = {
    JoinRefusal.NOT_JOINABLE: "EVENT_NOT_JOINABLE",
    JoinRefusal.STARTED: "EVENT_ALREADY_STARTED",
    JoinRefusal.ORGANIZER: "ORGANIZER_CANNOT_JOIN",
    JoinRefusal.ACCOUNT_SUSPENDED: "ACCOUNT_SUSPENDED",
    JoinRefusal.PHONE_VERIFICATION_REQUIRED: "PHONE_VERIFICATION_REQUIRED",
    JoinRefusal.RISK_ACKNOWLEDGMENT_REQUIRED: "RISK_ACKNOWLEDGMENT_REQUIRED",
    JoinRefusal.RESTRICTION_NOT_MET: "EVENT_RESTRICTION_NOT_MET",
    JoinRefusal.GENDER_NOT_DECLARED: "GENDER_NOT_DECLARED",
    JoinRefusal.JOIN_RIGHT_REQUIRED: "PRIVATE_EVENT_JOIN_RIGHT_REQUIRED",
}


@dataclass(frozen=True)
class JoinCheck:
    verdict: JoinVerdict
    right: JoinRight
    restricted: bool


async def check_join(
    participations: ParticipationRepository,
    eligibility: ParticipantEligibilityReader,
    blocks: BlockReader,
    join_rights: EventJoinRightReader,
    event: EventFacts,
    counter: EventCounter | None,
    user_id: UUID,
    now: datetime,
) -> JoinCheck:
    """Runs the one join evaluator for a Join action (join or join the Waitlist) and raises the
    contract error of the first failed rule; an organizer block answers EVENT_NOT_FOUND."""
    check = await evaluate_join_check(
        participations, eligibility, blocks, join_rights, event, counter, user_id, now
    )
    verdict = check.verdict
    if verdict.refusal is JoinRefusal.BLOCKED_BY_ORGANIZER:
        raise EventNotFoundError
    if verdict.refusal is not None:
        raise JoinRefusedError(REFUSAL_CODE[verdict.refusal])
    return check


async def evaluate_join_check(
    participations: ParticipationRepository,
    eligibility: ParticipantEligibilityReader,
    blocks: BlockReader,
    join_rights: EventJoinRightReader,
    event: EventFacts,
    counter: EventCounter | None,
    user_id: UUID,
    now: datetime,
) -> JoinCheck:
    """Loads the facts of the join rules for one user and runs the one evaluator, without raising:
    the verdict carries the first failed rule, if any."""
    restricted = bool(await participations.list_active_restrictions(user_id, now))
    right = _NO_RIGHT
    if event.type == PRIVATE:
        right = await join_rights.get_join_right(event.event_id, user_id)
    start_at = counter.start_at if counter is not None else event.start_at
    verdict = evaluate_join(
        JoinFacts(
            event=event,
            counter=counter,
            viewer_id=user_id,
            now=now,
            eligibility=await eligibility.get_eligibility(user_id, start_at.date()),
            restricted=restricted,
            blocked_by_organizer=await blocks.has_blocked(event.organizer_id, user_id),
            has_join_right=right.granted,
        )
    )
    return JoinCheck(verdict=verdict, right=right, restricted=restricted)


async def record_private_link_use(
    private_links: PrivateLinkUseService,
    session: AsyncSession,
    right: JoinRight,
    event_id: UUID,
    user_id: UUID,
) -> None:
    """Counts one link use for an accepted Join action through a private link (D-P3)."""
    if right.via != "private_link":
        return
    try:
        await private_links.record_join_use(session, event_id, user_id)
    except PrivateLinkInvalid as error:
        raise PrivateLinkInvalidError from error
