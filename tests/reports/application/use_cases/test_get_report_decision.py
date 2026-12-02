import asyncio
from collections.abc import Collection, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from app.common.contracts.people import PersonRefValue
from app.common.localization.service import reset_locale, set_locale
from app.modules.reports.application.use_cases.get_report_decision import GetReportDecisionUseCase
from app.modules.reports.domain.entities import DecisionRecord
from app.modules.reports.domain.enums import ActionType, RestrictionKind, TargetType
from app.modules.reports.domain.exceptions import ReportDecisionNotFoundError

NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
SUBJECT = uuid4()


def _record(**changes: object) -> DecisionRecord:
    values: dict[str, object] = {
        "id": uuid4(),
        "action_type": ActionType.SUSPEND,
        "restriction_kind": None,
        "target_type": TargetType.USER,
        "target_id": SUBJECT,
        "subject_user_id": SUBJECT,
        "target_title": "Aigerim",
        "rule_code": "P12",
        "reason": "Facts relied on.",
        "created_at": NOW - timedelta(days=1),
        "starts_at": NOW - timedelta(days=1),
        "ends_at": NOW + timedelta(days=6),
        "appeal_until": NOW + timedelta(days=13),
        "finalized": False,
        "ended": False,
        "is_reverted": False,
        "appeal_case_id": None,
    }
    values.update(changes)
    return DecisionRecord(**values)  # type: ignore[arg-type]


class FakeDecisions:
    def __init__(self, record: DecisionRecord | None) -> None:
        self._record = record

    async def get_decision(self, subject_user_id: UUID, action_id: UUID) -> DecisionRecord | None:
        record = self._record
        if record is None or record.subject_user_id != subject_user_id or record.id != action_id:
            return None
        return record


class FakePeople:
    def __init__(self, deleted: bool = False) -> None:
        self._deleted = deleted

    async def get_person_refs(self, user_ids: Collection[UUID]) -> Mapping[UUID, PersonRefValue]:
        return {u: PersonRefValue(u, "Aigerim", None, self._deleted, False) for u in user_ids}

    async def search_by_display_name(
        self, query: str, offset: int, limit: int
    ) -> tuple[Sequence[PersonRefValue], int]:
        return [], 0


def _run(
    record: DecisionRecord | None,
    *,
    locale: str = "en",
    deleted: bool = False,
    user: UUID = SUBJECT,
):
    use_case = GetReportDecisionUseCase(
        FakeDecisions(record), FakePeople(deleted), clock=lambda: NOW
    )
    token = set_locale(locale)
    try:
        return asyncio.run(use_case.execute(user, record.id if record else uuid4()))
    finally:
        reset_locale(token)


def test_an_active_suspension_shows_rule_facts_and_the_appeal_path() -> None:
    dto = _run(_record())

    assert dto.status == "active" and dto.can_appeal is True
    assert (dto.title, dto.rule.code, dto.rule.title) == (
        "Suspension",
        "P12",
        "Harassment, threats or doxxing",
    )
    assert dto.facts == "Facts relied on." and dto.target.title == "Aigerim"
    assert dto.appeal_until == NOW + timedelta(days=13)


def test_another_user_or_a_missing_decision_is_not_found() -> None:
    record = _record()

    with pytest.raises(ReportDecisionNotFoundError):
        _run(record, user=uuid4())
    with pytest.raises(ReportDecisionNotFoundError):
        _run(None)


def test_the_title_of_a_hidden_profile_photo_follows_the_image_kind() -> None:
    avatar = _run(
        _record(
            action_type=ActionType.HIDE_PROFILE_PHOTO, target_type=TargetType.AVATAR, ends_at=None
        )
    )
    cover = _run(
        _record(
            action_type=ActionType.HIDE_PROFILE_PHOTO,
            target_type=TargetType.COVER_PHOTO,
            ends_at=None,
        )
    )

    assert (avatar.title, cover.title) == ("Profile photo hidden", "Cover photo hidden")


def test_a_report_category_rule_uses_the_category_title() -> None:
    assert _run(_record(rule_code="R6")).rule.title == "Harassment or stalking"


def test_a_restriction_names_its_kind_and_a_missing_snapshot_falls_back_to_the_person() -> None:
    dto = _run(
        _record(
            action_type=ActionType.RESTRICT,
            restriction_kind=RestrictionKind.INVITATION_COOLDOWN,
            target_title=None,
        )
    )
    deleted = _run(_record(target_title=None), deleted=True, locale="ru")
    unknown = _run(_record(target_title=None, target_type=TargetType.EVENT, target_id=uuid4()))

    assert (
        dto.restriction_kind is RestrictionKind.INVITATION_COOLDOWN
        and dto.target.title == "Aigerim"
    )
    assert deleted.target.title == "Удалённый пользователь"
    assert unknown.target.title == "Content"


def test_a_closed_window_a_filed_appeal_or_a_revert_end_the_appeal_path() -> None:
    elapsed = _run(_record(appeal_until=NOW - timedelta(seconds=1)))
    filed = _run(_record(appeal_case_id=uuid4()))
    reverted = _run(_record(is_reverted=True))

    assert (elapsed.can_appeal, elapsed.appeal_until) == (False, None)
    assert filed.can_appeal is False and filed.appeal_case_id is not None
    assert reverted.status == "reverted" and reverted.can_appeal is False
