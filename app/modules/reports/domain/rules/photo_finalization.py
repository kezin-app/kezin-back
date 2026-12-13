"""When an image hide becomes final, and when the automatic R13 hide is lifted again
(reports.md §7; BRQ-11 R8, R10, A12, AC10, AC11; D-E10-1, D-39)."""

from collections.abc import Sequence
from datetime import datetime
from typing import Final

from app.modules.reports.domain.entities import FinalizationState, TargetHide
from app.modules.reports.domain.enums import (
    ActionType,
    ActorKind,
    AppealOutcome,
    CaseOutcome,
    TargetType,
)
from app.modules.reports.domain.rules.case_reply import is_replyable

IMAGE_TARGETS: Final = frozenset({TargetType.AVATAR, TargetType.COVER_PHOTO, TargetType.PHOTO})
# Every action that takes an image out of sight.
IMAGE_HIDE_ACTIONS: Final = frozenset(
    {ActionType.HIDE_PROFILE_PHOTO, ActionType.HIDE_CONTENT, ActionType.REMOVE_CONTENT}
)


def claim_unfounded(outcome: CaseOutcome | None, appeal_outcome: AppealOutcome | None) -> bool:
    """The claim was answered `no_violation_found` and no appeal overturned that."""
    return outcome is CaseOutcome.NO_VIOLATION_FOUND and appeal_outcome is not AppealOutcome.UPHELD


def hides_to_lift(hides: Sequence[TargetHide]) -> list[TargetHide]:
    """The automatic hides of one image to restore after an unfounded claim (BRQ-11 R8, D-39).

    All of them or none: the image stays hidden while staff hid it themselves, while a case with
    its own automatic hide still waits for a reply, when such a claim was upheld, or once a hide
    of it is final (the file is gone). `hides` is every hide of the image.
    """
    standing = [hide for hide in hides if not hide.action.is_reverted]
    if any(hide.finalized for hide in hides):
        return []
    for hide in standing:
        if hide.action.actor_kind is not ActorKind.SYSTEM:
            return []
        if hide.case_kind is None or hide.case_status is None:
            return []
        if is_replyable(hide.case_kind, hide.case_status):
            return []
        if hide.case_outcome is CaseOutcome.ACTION_TAKEN:
            return []
        if hide.case_appeal_outcome is AppealOutcome.UPHELD:
            return []
    return standing


def can_finalize(state: FinalizationState, now: datetime) -> bool:
    """A hide is finalized after its appeal window, with no appeal pending, not reverted.

    A system hide from an R13 objection also waits until the case is decided or its 20-day
    deadline passed, so a late moderator `restore` of an unfounded claim stays possible within
    the limit of BRQ-11 R8 (D-E10-1). The automatic hide of an unfounded claim never removes the
    file: it stays only for another case on the image, and becomes final with that case's hide
    when its claim is upheld (D-39). Reads facts only.
    """
    action = state.action
    if state.finalized or action.is_reverted or state.has_pending_appeal:
        return False
    if action.appeal_until is None or action.appeal_until > now:
        return False
    if not state.is_system_hide:
        return True
    if state.claim_unfounded and not state.target_hide_finalized:
        return False
    return state.case_decided or (state.case_due_at is not None and state.case_due_at <= now)
