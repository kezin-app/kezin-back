"""Field rules of a new report (reports.md §2.1, §8; BRQ-11 S1, A2, A5, A12, S5)."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

from app.modules.reports.domain.enums import Category, TargetType
from app.modules.reports.domain.exceptions import (
    ReportCategoryNotAllowedError,
    ReportImageRightsTargetInvalidError,
    ReportOfflineDateRequiredError,
    ReportTargetIdRequiredError,
)
from app.modules.reports.domain.rules.categories import (
    SYSTEM_ONLY_CATEGORIES,
    is_category_allowed,
)

# The reporter's "today" is the Asia/Almaty calendar date (D-21), as the case-number year is.
REPORT_TIMEZONE = ZoneInfo("Asia/Almaty")

IMAGE_TARGET_TYPES: frozenset[TargetType] = frozenset(
    {TargetType.AVATAR, TargetType.COVER_PHOTO, TargetType.PHOTO}
)
# An invitation is reported only by the invitee's one-tap operation (reports.yaml).
ONE_TAP_ONLY_TARGET_TYPES: frozenset[TargetType] = frozenset({TargetType.INVITATION})


def validate_new_report(
    *,
    target_type: TargetType,
    has_target_id: bool,
    category: Category,
    happened_offline: bool,
    offline_date: date | None,
    is_depicted_person: bool,
    today: date,
) -> None:
    """Raises the contract error of the first rule a report breaks; `today` is the clock date."""
    if category in SYSTEM_ONLY_CATEGORIES or target_type in ONE_TAP_ONLY_TARGET_TYPES:
        raise ReportCategoryNotAllowedError
    if target_type is not TargetType.PLATFORM and not has_target_id:
        raise ReportTargetIdRequiredError
    if not is_category_allowed(target_type, category):
        raise ReportCategoryNotAllowedError
    if happened_offline and (offline_date is None or offline_date > today):
        raise ReportOfflineDateRequiredError
    if is_depicted_person and (
        category is not Category.R13 or target_type not in IMAGE_TARGET_TYPES
    ):
        raise ReportImageRightsTargetInvalidError


def report_local_date(moment: datetime) -> date:
    return moment.astimezone(REPORT_TIMEZONE).date()


def validate_guest_complaint(
    *,
    target_type: TargetType,
    has_event_id: bool,
    category: Category,
    happened_offline: bool,
    offline_date: date | None,
    today: date,
) -> None:
    """A guest complains about an event or the platform only; the categories are those of the
    target type (BRQ-11 A1; BRQ-01 A6)."""
    if category in SYSTEM_ONLY_CATEGORIES:
        raise ReportCategoryNotAllowedError
    if target_type is TargetType.EVENT and not has_event_id:
        raise ReportTargetIdRequiredError
    if not is_category_allowed(target_type, category, guest=True):
        raise ReportCategoryNotAllowedError
    if happened_offline and (offline_date is None or offline_date > today):
        raise ReportOfflineDateRequiredError
