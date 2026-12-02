"""The staff age-review view from a stored review (users.admin.yaml `AdminAgeReview`)."""

from collections.abc import Mapping
from uuid import UUID

from app.modules.users.application.dto import AdminAgeReviewDto
from app.modules.users.domain.entities import AdminAgeReviewRecord, StaffRef


def admin_age_review(
    record: AdminAgeReviewRecord, staff: Mapping[UUID, StaffRef]
) -> AdminAgeReviewDto:
    return AdminAgeReviewDto(
        review_id=record.id,
        status=record.status,
        first_date_of_birth=record.first_date_of_birth,
        attempted_date_of_birth=record.attempted_date_of_birth,
        flagged_until=record.flagged_until,
        created_at=record.created_at,
        decided_at=record.decided_at,
        decided_by=None if record.decided_by is None else staff.get(record.decided_by),
        decision_note=record.decision_note,
    )
