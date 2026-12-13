from app.common.clock import Clock, utc_now
from app.modules.reports.application.mappers.event_review_event_mapper import ActionRejected
from app.modules.reports.domain.enums import ActionType
from app.modules.reports.domain.interfaces.repositories import EventReviewRepository

REJECTION_REASONS = frozenset({"state_changed", "review_round_changed", "already_applied"})
# A decision on a review: when events did not apply it, the case is open again (adversary F8).
REVIEW_DECISIONS = frozenset({ActionType.APPROVE_EVENT, ActionType.DECLINE_EVENT})


class ApplyEventActionRejectedUseCase:
    """`events.moderation_action.rejected`: events did not apply an action because the event
    changed meanwhile (reports.md §2.7, §6.2; D-21).

    The action keeps `rejected_at` and the reason (the only annotation: staff see it as "not
    applied", the subject never does) and is never retried. When it was an approval or a decline
    of a review, the case is reopened so a moderator decides again.

    `already_applied` means the event already has the result of the action, so the case stays
    decided. Approving an event seen as published is the post-publication "keep published"
    decision (BRQ-13 S1): there is nothing to apply, so it is not marked as rejected either.
    """

    def __init__(self, reviews: EventReviewRepository, clock: Clock = utc_now) -> None:
        self._reviews = reviews
        self._clock = clock

    async def execute(self, rejected: ActionRejected) -> bool:
        action = await self._reviews.get_rejected_action(rejected.action_id)
        if action is None:
            return False
        now = self._clock()
        reason = rejected.reason if rejected.reason in REJECTION_REASONS else "state_changed"
        already_applied = reason == "already_applied"
        if (
            already_applied
            and action.action_type is ActionType.APPROVE_EVENT
            and action.expected_target_state == "published"
        ):
            return True
        await self._reviews.mark_rejected(action.id, reason, rejected.rejected_at)
        if (
            not already_applied
            and action.action_type in REVIEW_DECISIONS
            and action.case_id is not None
        ):
            await self._reviews.reopen_case(action.case_id, now)
        return True
