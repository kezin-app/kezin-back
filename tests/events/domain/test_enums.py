from enum import StrEnum

import pytest

from app.modules.events.domain import enums
from app.modules.events.infrastructure.persistence.sqlalchemy_models import EventModel

EXPECTED_CHECKS = {
    "type": enums.EventType,
    "state": enums.EventState,
    "join_policy": enums.JoinPolicy,
    "restriction_gender": enums.RestrictionGender,
    "restriction_justification_value": enums.RestrictionJustification,
    "skill_level": enums.SkillLevel,
    "cancel_reason_code": enums.CancelReasonCode,
    "cancelled_by": enums.ActorKind,
}


def _check_sql(name: str) -> str:
    constraint = next(
        item
        for item in EventModel.__table__.constraints
        if getattr(item, "name", "") == f"ck_events_{name}"
    )
    return str(constraint.sqltext)


@pytest.mark.parametrize(("name", "enum"), EXPECTED_CHECKS.items())
def test_each_enum_matches_its_check_constraint(name: str, enum: type[StrEnum]) -> None:
    sql = _check_sql(name)

    for member in enum:
        assert f"'{member.value}'" in sql
    assert sql.count("'") // 2 == len(enum)


def test_languages_and_review_reasons_match_their_checks() -> None:
    languages = _check_sql("languages")
    reasons = _check_sql("review_reasons")

    assert all(f"'{member.value}'" in languages for member in enums.EventLanguage)
    assert all(f"'{member.value}'" in reasons for member in enums.ReviewReason)
