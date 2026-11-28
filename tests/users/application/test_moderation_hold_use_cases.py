import asyncio
from collections.abc import Collection
from datetime import UTC, date, datetime, timedelta
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.users.application.dto import (
    AgeCheckDecision,
    HoldReleaseResult,
    ModerationActionApplied,
    ModerationHoldEnd,
)
from app.modules.users.application.use_cases.apply_moderation_action import (
    ApplyModerationActionUseCase,
)
from app.modules.users.application.use_cases.release_moderation_hold import (
    ReleaseModerationHoldUseCase,
)
from app.modules.users.application.use_cases.start_under_age_deletion import (
    StartUnderAgeDeletionUseCase,
)
from app.modules.users.domain.entities import ConsentRecord, IdentityFlag, NewIdentityFlag
from app.modules.users.domain.enums import (
    AccountHoldKind,
    AccountHoldSource,
    ConsentMethod,
    ConsentType,
    DeletionEventReason,
    DeletionReason,
    DeletionSource,
    HoldReleaseCause,
    IdentityFlagReason,
    UserStatus,
)
from app.modules.users.domain.exceptions import AccountDeletionHoldNotAppliedError
from app.modules.users.infrastructure.integrations.weekday_working_day_calendar_reader import (
    WeekdayWorkingDayCalendarReader,
)
from tests.access_state import AccessStateStoreSpy
from tests.users.fakes import (
    AccountDeletionRepositoryFake,
    AccountHoldRepositoryFake,
    ConsentRepositoryFake,
    OutboxSpy,
    SessionServiceSpy,
    SessionWithInfo,
)

# A Saturday: fifteen weekdays later is Friday 18 December.
NOW = datetime(2026, 11, 28, 9, 0, tzinfo=UTC)
DUE_ON = date(2026, 12, 18)
HASHES = ("a" * 64, "b" * 64)


class AccountReaderFake:
    def __init__(self, erased: Collection[UUID] = ()) -> None:
        self.erased = frozenset(erased)

    async def filter_erased(self, user_ids: Collection[UUID]) -> frozenset[UUID]:
        return self.erased & frozenset(user_ids)


class IdentityReaderFake:
    async def get_identity_hashes(self, user_id: UUID) -> tuple[str, ...]:
        return HASHES


class FlagsFake:
    def __init__(self) -> None:
        self.flags: list[IdentityFlag] = []

    async def get_active_flag(self, identity_hash: str, now: datetime) -> IdentityFlag | None:
        active = [
            f for f in self.flags if f.identity_hash == identity_hash and f.flagged_until > now
        ]
        return active[-1] if active else None

    async def insert_flag(self, flag: NewIdentityFlag, now: datetime) -> IdentityFlag:
        stored = IdentityFlag(
            id=uuid4(),
            identity_hash=flag.identity_hash,
            reason=flag.reason,
            flagged_until=flag.flagged_until,
            first_date_of_birth=flag.first_date_of_birth,
            user_id=flag.user_id,
            created_at=now,
        )
        self.flags.append(stored)
        return stored


class Harness:
    def __init__(self, *, status: UserStatus = UserStatus.ACTIVE) -> None:
        self.holds = AccountHoldRepositoryFake()
        self.deletions = AccountDeletionRepositoryFake(self.holds)
        self.flags = FlagsFake()
        self.consents = ConsentRepositoryFake()
        self.outbox = OutboxSpy()
        self.sessions = SessionServiceSpy()
        self.access_state = AccessStateStoreSpy()
        self.session = SessionWithInfo()
        self.erased: set[UUID] = set()
        self.user_id = self.holds.add_account(status=status)

    def _accounts(self) -> AccountReaderFake:
        return AccountReaderFake(self.erased)

    def apply(self, action: ModerationActionApplied) -> bool:
        return asyncio.run(
            ApplyModerationActionUseCase(
                self.holds,
                self._accounts(),
                cast(Any, IdentityReaderFake()),
                self.flags,
                self.outbox,
                cast(Any, self.sessions),
                self.access_state,
                cast(AsyncSession, self.session),
                clock=lambda: NOW,
            ).execute(action)
        )

    def release(
        self, source_ref: UUID, cause: HoldReleaseCause, *, target_type: str = "user"
    ) -> bool:
        return asyncio.run(
            ReleaseModerationHoldUseCase(
                self.holds,
                self._accounts(),
                self.outbox,
                cast(Any, self.sessions),
                self.access_state,
                cast(AsyncSession, self.session),
                clock=lambda: NOW,
            ).execute(
                ModerationHoldEnd(
                    source_ref=source_ref, target_type=target_type, target_id=self.user_id
                ),
                cause,
            )
        )

    def age_check(self, *, user_id: UUID | None = None) -> bool:
        return asyncio.run(
            StartUnderAgeDeletionUseCase(
                self.holds,
                self.deletions,
                self.consents,
                self._accounts(),
                WeekdayWorkingDayCalendarReader(),
                self.outbox,
                cast(Any, self.sessions),
                self.access_state,
                cast(AsyncSession, self.session),
                clock=lambda: NOW,
            ).execute(AgeCheckDecision(action_id=uuid4(), user_id=user_id or self.user_id))
        )

    def action(self, action_type: str = "suspend", **changes: Any) -> ModerationActionApplied:
        fields: dict[str, Any] = {
            "action_id": uuid4(),
            "case_id": uuid4(),
            "action_type": action_type,
            "target_type": "user",
            "target_id": self.user_id,
            "rule_code": "P19",
            "is_suspected_minor": False,
            "starts_at": NOW,
            "ends_at": NOW + timedelta(days=7),
            "occurred_at": NOW,
        }
        fields.update(changes)
        return ModerationActionApplied(**fields)

    def status(self) -> UserStatus:
        return self.holds.accounts[self.user_id].derived.status

    def event_names(self) -> list[str]:
        return [event.name for event in self.outbox.events]


def test_a_suspend_adds_a_suspension_hold_with_the_action_facts() -> None:
    harness = Harness()
    action = harness.action()

    assert harness.apply(action) is True

    (hold,) = harness.holds.holds
    assert (hold.kind, hold.source, hold.source_ref) == (
        AccountHoldKind.SUSPENSION,
        AccountHoldSource.REPORTS_ACTION,
        action.action_id,
    )
    assert (hold.reason_code, hold.case_id, hold.starts_at, hold.ends_at) == (
        "p19",
        action.case_id,
        NOW,
        NOW + timedelta(days=7),
    )
    derived = harness.holds.accounts[harness.user_id].derived
    assert (derived.status, derived.status_until, derived.status_reason_code) == (
        UserStatus.SUSPENDED,
        NOW + timedelta(days=7),
        "p19",
    )
    assert harness.event_names() == ["users.user.status_changed"]
    assert harness.flags.flags == []


def test_a_ban_adds_a_ban_hold() -> None:
    harness = Harness()

    harness.apply(harness.action("ban", ends_at=None, rule_code=None))

    (hold,) = harness.holds.holds
    assert (hold.kind, hold.reason_code, hold.ends_at) == (AccountHoldKind.BAN, None, None)
    assert harness.status() is UserStatus.BANNED


@pytest.mark.parametrize("action_type", ["warn", "restrict", "hide_content"])
def test_a_warning_or_restriction_changes_nothing(action_type: str) -> None:
    harness = Harness()

    assert harness.apply(harness.action(action_type, is_suspected_minor=True)) is False

    assert harness.holds.holds == []
    assert harness.outbox.events == []
    assert harness.flags.flags == []


def test_an_action_on_another_target_changes_nothing() -> None:
    harness = Harness()

    assert harness.apply(harness.action("suspend", target_type="event")) is False

    assert harness.holds.holds == []
    assert harness.holds.locked == []


def test_a_re_emitted_action_leaves_one_hold() -> None:
    harness = Harness()
    action = harness.action()

    harness.apply(action)
    harness.apply(action)

    assert len(harness.holds.holds) == 1
    assert harness.event_names() == ["users.user.status_changed"]


def test_a_suspected_minor_suspension_flags_every_identity_hash_for_30_days() -> None:
    harness = Harness()
    action = harness.action(is_suspected_minor=True)

    harness.apply(action)
    harness.apply(action)

    assert [
        (f.identity_hash, f.reason, f.user_id, f.flagged_until, f.first_date_of_birth)
        for f in harness.flags.flags
    ] == [
        (hash_, IdentityFlagReason.SUSPECTED_MINOR, harness.user_id, NOW + timedelta(days=30), None)
        for hash_ in HASHES
    ]


def test_a_suspected_minor_ban_does_not_flag() -> None:
    harness = Harness()

    harness.apply(harness.action("ban", is_suspected_minor=True))

    assert harness.flags.flags == []


def test_an_unknown_or_erased_account_is_dropped() -> None:
    harness = Harness()
    unknown = harness.action(target_id=uuid4(), is_suspected_minor=True)
    harness.erased.add(harness.user_id)

    assert harness.apply(unknown) is False
    assert harness.apply(harness.action()) is False

    assert harness.holds.holds == []
    assert harness.flags.flags == []
    assert harness.outbox.events == []


def test_reverting_a_ban_leaves_the_active_suspension() -> None:
    harness = Harness()
    suspension, ban = harness.action(), harness.action("ban", ends_at=None)
    harness.apply(suspension)
    harness.apply(ban)
    assert harness.status() is UserStatus.BANNED

    assert harness.release(
        ban.action_id, HoldReleaseCause.MODERATION_REVERTED
    ) == HoldReleaseResult(released=True, status_changed=True)

    assert harness.status() is UserStatus.SUSPENDED
    released = [hold for hold in harness.holds.holds if hold.released_at is not None]
    assert [(h.source_ref, h.release_cause) for h in released] == [
        (ban.action_id, HoldReleaseCause.MODERATION_REVERTED)
    ]
    assert harness.outbox.events[-1].payload["cause"] == "moderation_reverted"


def test_ending_a_suspension_makes_the_account_active() -> None:
    harness = Harness()
    suspension = harness.action()
    harness.apply(suspension)

    harness.release(suspension.action_id, HoldReleaseCause.MODERATION_ENDED)

    assert harness.status() is UserStatus.ACTIVE
    assert harness.outbox.events[-1].payload["cause"] == "moderation_ended"


def test_ending_a_suspension_under_a_pending_deletion_keeps_the_deletion() -> None:
    harness = Harness()
    suspension = harness.action()
    harness.apply(suspension)
    assert harness.age_check() is True

    result = harness.release(suspension.action_id, HoldReleaseCause.MODERATION_ENDED)

    # The hold is released although the status does not change.
    assert result == HoldReleaseResult(released=True, status_changed=False)
    assert harness.status() is UserStatus.DELETION_REQUESTED


def test_a_release_that_matches_no_hold_or_targets_no_account_changes_nothing() -> None:
    harness = Harness()
    suspension = harness.action()
    harness.apply(suspension)
    events = len(harness.outbox.events)

    assert harness.release(uuid4(), HoldReleaseCause.MODERATION_ENDED) == HoldReleaseResult(
        released=False, status_changed=False
    )
    assert harness.release(
        suspension.action_id, HoldReleaseCause.MODERATION_ENDED, target_type="event"
    ) == HoldReleaseResult(released=False, status_changed=False)

    assert harness.status() is UserStatus.SUSPENDED
    assert len(harness.outbox.events) == events


def test_an_erased_account_is_not_released() -> None:
    harness = Harness()
    suspension = harness.action()
    harness.apply(suspension)
    harness.erased.add(harness.user_id)

    assert harness.release(
        suspension.action_id, HoldReleaseCause.MODERATION_ENDED
    ) == HoldReleaseResult(released=False, status_changed=False)

    assert all(hold.released_at is None for hold in harness.holds.holds)


def test_an_age_check_starts_an_under_age_deletion() -> None:
    harness = Harness()

    assert harness.age_check() is True

    (deletion,) = harness.deletions.deletions
    assert (deletion.source, deletion.reason, deletion.due_on) == (
        DeletionSource.STAFF,
        DeletionReason.UNDER_AGE,
        DUE_ON,
    )
    (hold,) = harness.holds.holds
    assert (hold.kind, hold.source, hold.source_ref) == (
        AccountHoldKind.AGE_CHECK,
        AccountHoldSource.AGE_CHECK,
        deletion.id,
    )
    assert harness.status() is UserStatus.DELETION_REQUESTED
    assert [item[1:] for item in harness.sessions.revoked] == [(harness.user_id, "account_status")]
    requested = next(e for e in harness.outbox.events if e.name == "users.user.deletion_requested")
    assert requested.payload["reason"] == DeletionEventReason.UNDER_AGE.value
    assert harness.event_names()[-1] == "users.user.status_changed"
    assert harness.outbox.events[-1].payload["cause"] == "age_check"


def test_an_age_check_withdraws_a_granted_c5_before_the_hold() -> None:
    harness = Harness()
    harness.consents.records.append(
        ConsentRecord(
            id=uuid4(),
            user_id=harness.user_id,
            consent_type=ConsentType.C5,
            granted=True,
            documents=(),
            method=ConsentMethod.SETTINGS,
            recorded_at=NOW - timedelta(days=3),
        )
    )

    assert harness.age_check() is True

    latest = harness.consents.latest(harness.user_id, ConsentType.C5)
    assert latest is not None
    assert (latest.granted, latest.documents, latest.method, latest.recorded_at) == (
        False,
        (),
        ConsentMethod.DELETION,
        NOW,
    )
    assert harness.event_names() == [
        "users.user.deletion_requested",
        "users.consent.changed",
        "users.user.status_changed",
    ]


def test_an_age_check_writes_no_consent_without_a_granted_c5() -> None:
    harness = Harness()

    assert harness.age_check() is True

    assert harness.consents.records == []
    assert "users.consent.changed" not in harness.event_names()


def test_an_age_check_keeps_the_identity_flag() -> None:
    harness = Harness()
    harness.apply(harness.action(is_suspected_minor=True))

    harness.age_check()

    assert len(harness.flags.flags) == len(HASHES)


@pytest.mark.parametrize("status", [UserStatus.DELETION_REQUESTED, UserStatus.DELETED])
def test_an_account_already_leaving_is_left_unchanged(status: UserStatus) -> None:
    harness = Harness(status=status)

    assert harness.age_check() is False

    assert harness.deletions.deletions == []
    assert harness.outbox.events == []
    assert harness.sessions.revoked == []


def test_an_open_deletion_row_leaves_the_account_unchanged() -> None:
    harness = Harness()
    harness.deletions.add_sign_in_blocked(harness.user_id, due_on=DUE_ON)

    assert harness.age_check() is False

    assert harness.holds.holds == []
    assert harness.outbox.events == []


def test_an_unknown_or_erased_account_starts_no_deletion() -> None:
    harness = Harness()
    harness.erased.add(harness.user_id)

    assert harness.age_check() is False
    assert harness.age_check(user_id=uuid4()) is False

    assert harness.deletions.deletions == []


def test_a_hold_without_the_status_change_is_never_committed() -> None:
    harness = Harness()

    async def duplicate(user_id: UUID, hold: Any, now: datetime) -> None:
        return None

    harness.holds.insert_hold = duplicate  # type: ignore[method-assign]

    with pytest.raises(AccountDeletionHoldNotAppliedError):
        harness.age_check()


def test_a_stale_or_inverted_window_is_dropped_and_a_normal_one_acts() -> None:
    harness = Harness()
    past = harness.action(ends_at=NOW - timedelta(seconds=1))
    now_ends = harness.action(ends_at=NOW)
    inverted = harness.action(
        starts_at=NOW + timedelta(days=2),
        ends_at=NOW + timedelta(days=1),
        is_suspected_minor=True,
    )

    assert [harness.apply(past), harness.apply(now_ends), harness.apply(inverted)] == [
        False,
        False,
        False,
    ]

    assert harness.holds.holds == []
    assert harness.flags.flags == []
    assert harness.outbox.events == []
    assert harness.apply(harness.action(ends_at=NOW + timedelta(seconds=1))) is True
    assert harness.status() is UserStatus.SUSPENDED


def test_a_stale_action_is_logged_at_info(caplog: pytest.LogCaptureFixture) -> None:
    harness = Harness()

    with caplog.at_level("INFO"):
        harness.apply(harness.action(ends_at=NOW - timedelta(days=1)))

    assert "moderation_action_stale" in caplog.text


def _flag(harness: Harness, reason: IdentityFlagReason, user_id: UUID | None) -> None:
    harness.flags.flags.append(
        IdentityFlag(
            id=uuid4(),
            identity_hash=HASHES[0],
            reason=reason,
            flagged_until=NOW + timedelta(days=3),
            first_date_of_birth=None,
            user_id=user_id,
            created_at=NOW,
        )
    )


@pytest.mark.parametrize(
    ("reason", "owner"),
    [
        (IdentityFlagReason.UNDER_AGE_REGISTRATION, "same"),
        (IdentityFlagReason.SUSPECTED_MINOR, "other"),
    ],
)
def test_an_existing_flag_of_another_reason_or_user_does_not_replace_the_new_one(
    reason: IdentityFlagReason, owner: str
) -> None:
    harness = Harness()
    _flag(harness, reason, harness.user_id if owner == "same" else uuid4())

    harness.apply(harness.action(is_suspected_minor=True))

    added = [
        f
        for f in harness.flags.flags
        if f.user_id == harness.user_id and f.reason is IdentityFlagReason.SUSPECTED_MINOR
    ]
    assert sorted(f.identity_hash for f in added) == sorted(HASHES)
    assert {f.flagged_until for f in added} == {NOW + timedelta(days=30)}


@pytest.mark.parametrize("action_type", ["ban", "suspend"])
def test_a_hold_applied_under_a_pending_deletion_keeps_the_deletion(action_type: str) -> None:
    harness = Harness()
    harness.age_check()
    events = len(harness.outbox.events)

    harness.apply(harness.action(action_type))

    assert harness.status() is UserStatus.DELETION_REQUESTED
    assert len(harness.outbox.events) == events
    assert len(harness.holds.holds) == 2


def test_a_second_ban_adds_a_second_hold_and_keeps_the_account_banned() -> None:
    harness = Harness()
    first, second = harness.action("ban", ends_at=None), harness.action("ban", ends_at=None)

    harness.apply(first)
    harness.apply(second)

    assert len(harness.holds.holds) == 2
    assert harness.status() is UserStatus.BANNED
    assert harness.event_names() == ["users.user.status_changed"]
