from collections.abc import Mapping
from uuid import UUID

from app.common.contracts.people import PersonRefValue
from app.common.localization.service import translate
from app.modules.reports.application.dto import AdminCaseListItemDto
from app.modules.reports.application.mappers.target_title_mapper import localized_target_title
from app.modules.reports.domain.entities import AdminCaseListEntry
from app.modules.reports.domain.enums import TargetType


def admin_case_list_item(
    entry: AdminCaseListEntry, people: Mapping[UUID, PersonRefValue]
) -> AdminCaseListItemDto:
    """A row of the staff case list; a platform target without a snapshot shows "Kezin"."""
    return AdminCaseListItemDto(
        case_id=entry.case_id,
        case_number=entry.case_number,
        case_group_id=entry.case_group_id,
        kind=entry.kind,
        status=entry.status.value,
        outcome=entry.outcome,
        category=entry.category,
        severity=entry.severity,
        target_type=entry.target_type,
        target_id=entry.target_id,
        target_title=(
            localized_target_title(entry.target_type, entry.target_title)[:200]
            if entry.target_title
            else None
        )
        or (
            translate("report_target_platform")
            if entry.target_type is TargetType.PLATFORM
            else entry.case_number
        ),
        reporter=None if entry.reporter_user_id is None else people.get(entry.reporter_user_id),
        target_owner=(
            None if entry.target_owner_user_id is None else people.get(entry.target_owner_user_id)
        ),
        is_bad_faith=entry.is_bad_faith,
        created_at=entry.created_at,
        due_at=entry.due_at,
    )
