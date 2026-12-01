from datetime import UTC, date, datetime

import pytest

from app.modules.reports.domain.enums import Category, TargetType
from app.modules.reports.domain.exceptions import (
    ReportCategoryNotAllowedError,
    ReportImageRightsTargetInvalidError,
    ReportOfflineDateRequiredError,
    ReportTargetIdRequiredError,
)
from app.modules.reports.domain.rules.report_validation import (
    report_local_date,
    validate_new_report,
)

TODAY = date(2026, 12, 1)


def _validate(**overrides: object) -> None:
    fields: dict[str, object] = {
        "target_type": TargetType.EVENT,
        "has_target_id": True,
        "category": Category.R5,
        "happened_offline": False,
        "offline_date": None,
        "is_depicted_person": False,
        "today": TODAY,
    }
    fields.update(overrides)
    validate_new_report(**fields)  # type: ignore[arg-type]


def test_a_valid_report_passes() -> None:
    _validate()
    _validate(target_type=TargetType.PLATFORM, has_target_id=False, category=Category.R15)
    _validate(happened_offline=True, offline_date=TODAY)
    _validate(target_type=TargetType.AVATAR, category=Category.R13, is_depicted_person=True)


@pytest.mark.parametrize(
    "overrides",
    [
        {"category": Category.R10},
        {"category": Category.R15},
        {"target_type": TargetType.INVITATION, "category": Category.R11},
        {"target_type": TargetType.AVATAR, "category": Category.R1},
    ],
)
def test_a_category_not_offered_for_the_target_is_refused(overrides: dict[str, object]) -> None:
    with pytest.raises(ReportCategoryNotAllowedError):
        _validate(**overrides)


def test_a_target_other_than_platform_needs_its_id() -> None:
    with pytest.raises(ReportTargetIdRequiredError):
        _validate(has_target_id=False)


@pytest.mark.parametrize("offline_date", [None, date(2026, 12, 2)])
def test_an_offline_report_needs_a_date_that_is_not_in_the_future(
    offline_date: date | None,
) -> None:
    with pytest.raises(ReportOfflineDateRequiredError):
        _validate(happened_offline=True, offline_date=offline_date)


def test_a_date_is_ignored_when_the_meeting_was_not_offline() -> None:
    _validate(happened_offline=False, offline_date=date(2030, 1, 1))


@pytest.mark.parametrize(
    "overrides",
    [
        {"is_depicted_person": True},
        {"target_type": TargetType.AVATAR, "category": Category.R12, "is_depicted_person": True},
        {"target_type": TargetType.EVENT, "category": Category.R5, "is_depicted_person": True},
    ],
)
def test_the_depicted_person_statement_needs_r13_on_an_image(overrides: dict[str, object]) -> None:
    with pytest.raises(ReportImageRightsTargetInvalidError):
        _validate(**overrides)


def test_the_reporters_today_is_the_almaty_date() -> None:
    assert report_local_date(datetime(2026, 11, 30, 20, 0, tzinfo=UTC)) == date(2026, 12, 1)
