import asyncio
from datetime import UTC, datetime
from typing import Any, cast
from uuid import uuid4

import pytest

from app.common.contracts.automated_decisions import AutomatedDecisionInfo
from app.common.contracts.reliability import OwnReliability, RestrictionInfo
from app.common.exceptions.base import InvalidDependencyStateError
from app.modules.users.application.dto import OwnProfileDto
from app.modules.users.application.use_cases.get_own_profile import GetOwnProfileUseCase
from app.modules.users.domain.entities import AppProfile
from app.modules.users.domain.enums import CommercialSetBy, Gender
from app.modules.users.domain.exceptions import AppAccountMissingError
from tests.users.fakes import (
    AutomatedDecisionReaderFake,
    ProfileRepositoryFake,
    ReliabilityReaderFake,
    make_app_profile,
    make_profile_sources,
)

NOW = datetime(2026, 11, 27, 6, 0, tzinfo=UTC)


def _own(
    profile: AppProfile,
    *,
    reliability: ReliabilityReaderFake | None = None,
    decisions: AutomatedDecisionReaderFake | None = None,
) -> OwnProfileDto:
    use_case = GetOwnProfileUseCase(
        cast(Any, ProfileRepositoryFake(profile)),
        make_profile_sources(),
        cast(Any, reliability or ReliabilityReaderFake()),
        cast(Any, decisions or AutomatedDecisionReaderFake()),
        clock=lambda: NOW,
    )
    return asyncio.run(use_case.execute(profile.user_id, "en"))


def test_the_own_profile_adds_gender_commercial_and_reliability() -> None:
    profile = make_app_profile(
        gender=Gender.FEMALE, is_commercial=True, commercial_set_by=CommercialSetBy.USER
    )

    own = _own(profile)

    assert own.public.user_id == profile.user_id
    assert own.gender is Gender.FEMALE
    assert own.commercial_set_by is CommercialSetBy.USER
    assert (own.reliability.percent, own.reliability.confirmations_counted) == (None, 0)
    assert own.reliability.restriction is None


def _restricted(appeal_status: str) -> tuple[AppProfile, Any, ReliabilityReaderFake, Any]:
    profile = make_app_profile()
    decision_id = uuid4()
    restriction = RestrictionInfo(
        restriction_id=uuid4(),
        decision_id=decision_id,
        user_id=profile.user_id,
        source="automated",
        active=True,
        reason_code="R5",
        applied_at=NOW,
        ends_at=None,
    )
    decisions = AutomatedDecisionReaderFake(
        AutomatedDecisionInfo(
            decision_id=decision_id,
            decision_type="approval_only_joining",
            reason_text="Reliability 40% is below 60%",
            appeal_status=cast(Any, appeal_status),
            appeal_case_id=None,
        )
    )
    return (
        profile,
        decision_id,
        ReliabilityReaderFake(OwnReliability(40, 6, 2, restriction)),
        decisions,
    )


@pytest.mark.parametrize(
    ("appeal_status", "shown"),
    [("none", None), ("open", "under_review"), ("upheld", "upheld"), ("rejected", "rejected")],
)
def test_a_restriction_carries_the_decision_reason_and_appeal_state(
    appeal_status: str, shown: str | None
) -> None:
    profile, decision_id, reliability, decisions = _restricted(appeal_status)

    own = _own(profile, reliability=reliability, decisions=decisions)

    assert own.reliability.restriction is not None
    assert own.reliability.restriction.decision_id == decision_id
    assert own.reliability.restriction.since == NOW
    assert own.reliability.restriction.appeal_status == shown


def test_an_unknown_appeal_status_is_a_dependency_state_error() -> None:
    profile, _, reliability, decisions = _restricted("escalated")

    with pytest.raises(InvalidDependencyStateError):
        _own(profile, reliability=reliability, decisions=decisions)


def test_the_restriction_reason_comes_from_the_active_decision() -> None:
    profile = make_app_profile()
    decision_id = uuid4()
    applied_at = datetime(2026, 11, 1, tzinfo=UTC)
    restriction = RestrictionInfo(
        restriction_id=uuid4(),
        decision_id=decision_id,
        user_id=profile.user_id,
        source="automated",
        active=True,
        reason_code="R5",
        applied_at=applied_at,
        ends_at=None,
    )
    decisions = AutomatedDecisionReaderFake(
        AutomatedDecisionInfo(
            decision_id=decision_id,
            decision_type="approval_only_joining",
            reason_text="Reliability 40% is below 60%",
            appeal_status="open",
            appeal_case_id=uuid4(),
        )
    )

    own = _own(
        profile,
        reliability=ReliabilityReaderFake(OwnReliability(40, 6, 2, restriction)),
        decisions=decisions,
    )

    assert own.reliability.percent == 40
    assert own.reliability.restriction is not None
    assert own.reliability.restriction.since == applied_at
    assert own.reliability.restriction.decision_id == decision_id
    assert own.reliability.restriction.reason == "Reliability 40% is below 60%"
    assert own.reliability.restriction.appeal_status == "under_review"
    assert decisions.calls == [(profile.user_id, "approval_only_joining", "en")]


def test_a_restriction_without_a_decision_is_a_dependency_state_error() -> None:
    profile = make_app_profile()
    restriction = RestrictionInfo(
        restriction_id=uuid4(),
        decision_id=uuid4(),
        user_id=profile.user_id,
        source="automated",
        active=True,
        reason_code="R5",
        applied_at=NOW,
        ends_at=None,
    )

    with pytest.raises(InvalidDependencyStateError):
        _own(profile, reliability=ReliabilityReaderFake(OwnReliability(40, 6, 2, restriction)))


def test_a_missing_account_is_a_defect() -> None:
    use_case = GetOwnProfileUseCase(
        cast(Any, ProfileRepositoryFake()),
        make_profile_sources(),
        cast(Any, ReliabilityReaderFake()),
        cast(Any, AutomatedDecisionReaderFake()),
    )

    with pytest.raises(AppAccountMissingError):
        asyncio.run(use_case.execute(uuid4(), "ru"))
