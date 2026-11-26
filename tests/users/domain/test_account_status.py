from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from app.modules.users.domain.entities import AccountHold, DerivedAccountStatus
from app.modules.users.domain.enums import (
    AccountHoldKind,
    AccountHoldSource,
    HoldReleaseCause,
    UserStatus,
)
from app.modules.users.domain.rules.account_status import (
    ACTIVE_STATUS,
    derive_account_status,
    is_hold_active,
)

NOW = datetime(2026, 11, 26, 9, 0, tzinfo=UTC)
USER_ID = uuid4()


def _hold(
    kind: AccountHoldKind,
    *,
    ends_at: datetime | None = None,
    released_at: datetime | None = None,
    created_at: datetime = NOW - timedelta(days=1),
    reason_code: str | None = None,
    case_id: UUID | None = None,
) -> AccountHold:
    return AccountHold(
        hold_id=uuid4(),
        user_id=USER_ID,
        kind=kind,
        source=AccountHoldSource.REPORTS_ACTION,
        source_ref=uuid4(),
        reason_code=reason_code,
        case_id=case_id,
        starts_at=created_at,
        ends_at=ends_at,
        created_at=created_at,
        released_at=released_at,
        release_cause=HoldReleaseCause.MODERATION_ENDED if released_at else None,
    )


def test_no_hold_is_active() -> None:
    assert derive_account_status([], None, NOW) == ACTIVE_STATUS


@pytest.mark.parametrize(
    ("kinds", "expected"),
    [
        ([AccountHoldKind.SUSPENSION], UserStatus.SUSPENDED),
        ([AccountHoldKind.SUSPENSION, AccountHoldKind.BAN], UserStatus.BANNED),
        ([AccountHoldKind.BAN, AccountHoldKind.DELETION], UserStatus.DELETION_REQUESTED),
        ([AccountHoldKind.SUSPENSION, AccountHoldKind.AGE_CHECK], UserStatus.DELETION_REQUESTED),
        ([AccountHoldKind.DELETION, AccountHoldKind.MERGE], UserStatus.DELETED),
    ],
)
def test_the_highest_precedence_hold_decides(
    kinds: list[AccountHoldKind], expected: UserStatus
) -> None:
    holds = [_hold(kind) for kind in kinds]

    assert derive_account_status(holds, None, NOW).status == expected


def test_the_deciding_hold_gives_the_end_reason_and_case() -> None:
    case_id = uuid4()
    ends_at = NOW + timedelta(days=7)
    holds = [_hold(AccountHoldKind.SUSPENSION, ends_at=ends_at, reason_code="P3", case_id=case_id)]

    assert derive_account_status(holds, None, NOW) == DerivedAccountStatus(
        UserStatus.SUSPENDED, ends_at, "P3", case_id
    )


def test_a_deletion_outranks_a_ban_and_carries_no_suspension_fields() -> None:
    holds = [
        _hold(AccountHoldKind.BAN, reason_code="P9"),
        _hold(AccountHoldKind.DELETION),
    ]

    assert derive_account_status(holds, None, NOW) == DerivedAccountStatus(
        UserStatus.DELETION_REQUESTED, None, None, None
    )


def test_the_latest_created_hold_of_the_top_rank_decides() -> None:
    older = _hold(AccountHoldKind.SUSPENSION, created_at=NOW - timedelta(days=3), reason_code="A")
    newer = _hold(AccountHoldKind.SUSPENSION, created_at=NOW - timedelta(days=1), reason_code="B")

    assert derive_account_status([newer, older], None, NOW).status_reason_code == "B"


def test_released_and_ended_holds_do_not_count() -> None:
    released = _hold(AccountHoldKind.BAN, released_at=NOW - timedelta(hours=1))
    ended = _hold(AccountHoldKind.SUSPENSION, ends_at=NOW)

    assert not is_hold_active(released, NOW)
    assert not is_hold_active(ended, NOW)
    assert derive_account_status([released, ended], None, NOW) == ACTIVE_STATUS


def test_erasure_makes_the_account_deleted_without_hold_fields() -> None:
    holds = [_hold(AccountHoldKind.DELETION), _hold(AccountHoldKind.BAN, reason_code="P9")]

    assert derive_account_status(holds, NOW, NOW) == DerivedAccountStatus(
        UserStatus.DELETED, None, None, None
    )


def test_a_merge_hold_makes_the_account_deleted() -> None:
    assert derive_account_status([_hold(AccountHoldKind.MERGE)], None, NOW).status == (
        UserStatus.DELETED
    )
