from datetime import date

import pytest

from app.modules.reports.domain.enums import Category, TargetType
from app.modules.reports.domain.exceptions import (
    ReportCategoryNotAllowedError,
    ReportOfflineDateRequiredError,
    ReportTargetIdRequiredError,
)
from app.modules.reports.domain.rules.report_validation import validate_guest_complaint

TODAY = date(2026, 12, 1)


def _validate(**changes: object) -> None:
    values: dict[str, object] = {
        "target_type": TargetType.EVENT,
        "has_event_id": True,
        "category": Category.R5,
        "happened_offline": False,
        "offline_date": None,
        "today": TODAY,
    }
    values.update(changes)
    validate_guest_complaint(**values)  # type: ignore[arg-type]


def test_a_guest_may_complain_about_an_event_or_the_platform() -> None:
    _validate()
    _validate(target_type=TargetType.PLATFORM, has_event_id=False, category=Category.R16)


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"target_type": TargetType.USER, "category": Category.R6}, ReportCategoryNotAllowedError),
        ({"category": Category.R10}, ReportCategoryNotAllowedError),
        ({"category": Category.R12}, ReportCategoryNotAllowedError),
        ({"has_event_id": False}, ReportTargetIdRequiredError),
        ({"happened_offline": True}, ReportOfflineDateRequiredError),
        (
            {"happened_offline": True, "offline_date": date(2026, 12, 2)},
            ReportOfflineDateRequiredError,
        ),
    ],
)
def test_a_guest_complaint_that_breaks_a_rule_is_refused(
    changes: dict[str, object], error: type
) -> None:
    with pytest.raises(error):
        _validate(**changes)
