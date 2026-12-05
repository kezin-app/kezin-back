"""When an image hide becomes final (reports.md §7; BRQ-11 R8, R10, A12, AC10, AC11; D-E10-1)."""

from datetime import datetime

from app.modules.reports.domain.entities import FinalizationState


def can_finalize(state: FinalizationState, now: datetime) -> bool:
    """A hide is finalized after its appeal window, with no appeal pending, not reverted.

    A system hide from an R13 objection also waits until the case is decided or its 20-day
    deadline passed, so a late moderator `restore` of an unfounded claim stays possible within
    the limit of BRQ-11 R8 (D-E10-1). Reads facts only.
    """
    action = state.action
    if state.finalized or action.is_reverted or state.has_pending_appeal:
        return False
    if action.appeal_until is None or action.appeal_until > now:
        return False
    if not state.is_system_hide:
        return True
    return state.case_decided or (state.case_due_at is not None and state.case_due_at <= now)
