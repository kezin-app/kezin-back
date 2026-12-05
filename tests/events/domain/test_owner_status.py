"""What an owner's status change does to their events and which leaves count for A8
(`_lifecycle.md` T13; BRQ-13 A6, A7, A10; BRQ-04 A8; Decision Q-EVENTS-15)."""

import pytest

from app.modules.events.domain.rules.owner_status import (
    OwnerStatusEffect,
    counts_leave_after_change,
    owner_status_effect,
)


@pytest.mark.parametrize(
    ("status", "previous", "cause", "effect"),
    [
        ("suspended", "active", "moderation_applied", OwnerStatusEffect.UNPUBLISH),
        ("banned", "active", "moderation_applied", OwnerStatusEffect.UNPUBLISH),
        ("banned", "suspended", "moderation_applied", OwnerStatusEffect.UNPUBLISH),
        ("suspended", "active", "age_check", OwnerStatusEffect.UNPUBLISH),
        ("active", "suspended", "moderation_reverted", OwnerStatusEffect.RESUME),
        ("active", "banned", "moderation_reverted", OwnerStatusEffect.RESUME),
        ("active", "suspended", "moderation_ended", OwnerStatusEffect.NONE),
        ("suspended", "banned", "moderation_reverted", OwnerStatusEffect.UNPUBLISH),
        ("deletion_requested", "active", "deletion_requested", OwnerStatusEffect.NONE),
        ("active", "active", "merge", OwnerStatusEffect.NONE),
    ],
)
def test_the_status_pair_decides_the_effect(
    status: str, previous: str, cause: str, effect: OwnerStatusEffect
) -> None:
    assert owner_status_effect(status=status, previous_status=previous, cause=cause) is effect


@pytest.mark.parametrize(
    ("end_reason", "was_confirmed", "after_change", "counts"),
    [
        ("self", True, True, True),
        ("self", False, True, False),
        ("self", True, False, False),
        ("released", True, True, False),
        ("removed_by_moderation", True, True, False),
    ],
)
def test_only_a_confirmed_own_leave_after_a_change_counts(
    end_reason: str, was_confirmed: bool, after_change: bool, counts: bool
) -> None:
    assert (
        counts_leave_after_change(
            end_reason=end_reason, was_confirmed=was_confirmed, after_organizer_change=after_change
        )
        is counts
    )
