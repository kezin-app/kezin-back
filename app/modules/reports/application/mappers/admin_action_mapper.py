from collections.abc import Collection, Mapping
from datetime import datetime
from uuid import UUID

from app.common.contracts.people import PersonRefValue
from app.modules.reports.application.dto import AdminActionDto, StaffRefDto
from app.modules.reports.domain.entities import AdminActionRecord
from app.modules.reports.domain.rules.admin_action_status import action_status


def admin_action_dtos(
    records: Collection[AdminActionRecord],
    staff: Mapping[UUID, StaffRefDto],
    people: Mapping[UUID, PersonRefValue],
    now: datetime,
) -> tuple[AdminActionDto, ...]:
    return tuple(
        AdminActionDto(
            action=record,
            actor=None if record.actor_staff_id is None else staff.get(record.actor_staff_id),
            subject=None if record.subject_user_id is None else people.get(record.subject_user_id),
            status=action_status(
                starts_at=record.starts_at,
                ends_at=record.ends_at,
                is_reverted=record.reverted_by_action_id is not None,
                now=now,
            ),
        )
        for record in records
    )
