from collections.abc import Collection, Mapping
from datetime import datetime, timedelta
from uuid import UUID

from app.common.contracts.accounts import AccountReader
from app.common.contracts.media import MediaImageValue, MediaReader
from app.common.contracts.people import PersonReader, PersonRefValue
from app.common.localization.service import translate
from app.modules.reports.application.dto import (
    AdminActionDto,
    AdminCaseDetailDto,
    AdminCaseListItemDto,
    AdminPartyHistoryDto,
    AdminPoliceReportDto,
    AdminSeverityGuidanceDto,
    AdminTimelineEntryDto,
    StaffRefDto,
)
from app.modules.reports.application.mappers.admin_case_list_mapper import admin_case_list_item
from app.modules.reports.application.mappers.admin_deadlines_mapper import admin_deadlines
from app.modules.reports.application.mappers.staff_ref_mapper import staff_refs
from app.modules.reports.domain.entities import (
    AdminActionRecord,
    AdminCaseDetailRecord,
    AdminPartyHistoryRecord,
)
from app.modules.reports.domain.exceptions import ReportCaseNotFoundError
from app.modules.reports.domain.interfaces.repositories import (
    AdminActionRepository,
    AdminCaseRepository,
)
from app.modules.reports.domain.rules.admin_action_status import action_status
from app.modules.reports.domain.rules.severity import default_severity, suggested_severity

HISTORY_WINDOW = timedelta(days=365)
_NOT_PUNITIVE = ("approve_event", "restore", "lift_automated_decision")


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


async def build_admin_case_detail(
    case_id: UUID,
    *,
    cases: AdminCaseRepository,
    actions: AdminActionRepository,
    people: PersonReader,
    accounts: AccountReader,
    media: MediaReader,
    now: datetime,
) -> AdminCaseDetailDto:
    """The staff view of one case (`AdminReportCaseResponse`): snapshot and evidence images as
    restricted signed URLs, deadlines, timeline, actions, police reports, severity guidance and
    the prior cases of both parties. Reads only."""
    case = await cases.get_detail(case_id)
    if case is None:
        raise ReportCaseNotFoundError
    action_records = await actions.list_for_case(case_id)
    since = now - HISTORY_WINDOW
    reporter_history = await _history(cases, case.reporter_user_id, since, case.kind.value)
    owner_history = await _history(cases, case.target_owner_user_id, since, case.kind.value)
    guidance = await _guidance(cases, case, since)

    staff_ids: set[UUID | None] = {case.assignee_staff_id, case.replied_by_staff_id}
    staff_ids.update(entry.actor_staff_id for entry in case.timeline)
    staff_ids.update(record.actor_staff_id for record in action_records)
    staff_ids.update(report.recorded_by for report in case.police_reports)
    if case.appeal_subject is not None:
        staff_ids.add(case.appeal_subject.decided_by)
    known_staff = {staff_id for staff_id in staff_ids if staff_id is not None}

    person_ids = {case.reporter_user_id, case.target_owner_user_id, *known_staff}
    person_ids.update(record.subject_user_id for record in action_records)
    for history in (reporter_history, owner_history):
        if history is not None:
            for entry in history.recent_cases:
                person_ids.update((entry.reporter_user_id, entry.target_owner_user_id))
    known = {user_id for user_id in person_ids if user_id is not None}
    refs = await people.get_person_refs(known) if known else {}
    summaries = await accounts.get_account_summaries(known_staff) if known_staff else {}
    staff = staff_refs(known_staff, refs, summaries)

    snapshot_media = () if case.snapshot is None else case.snapshot.media_ids
    image_ids = (*snapshot_media, *case.evidence_media_ids)
    images = await media.get_restricted_images(image_ids) if image_ids else {}

    return AdminCaseDetailDto(
        case=case,
        category_name=translate(f"report_category_{case.category.value}"),
        severity_guidance=guidance,
        reporter=None if case.reporter_user_id is None else refs.get(case.reporter_user_id),
        target_owner=(
            None if case.target_owner_user_id is None else refs.get(case.target_owner_user_id)
        ),
        snapshot_images=_images(snapshot_media, images),
        evidence=_images(case.evidence_media_ids, images),
        is_target_removed=case.snapshot is not None
        and case.snapshot.payload.get("is_removed") is True,
        deadlines=admin_deadlines(
            created_at=case.created_at,
            legal_due_at=case.review_due_at or case.due_at,
            target_due_at=case.target_due_at,
            triage_due_at=case.triage_due_at,
            deadline_alerted_at=case.deadline_alerted_at,
            overdue_at=case.overdue_at,
            now=now,
        ),
        assignee=None if case.assignee_staff_id is None else staff.get(case.assignee_staff_id),
        replied_by=None
        if case.replied_by_staff_id is None
        else staff.get(case.replied_by_staff_id),
        appeal_decided_by=(
            None
            if case.appeal_subject is None or case.appeal_subject.decided_by is None
            else staff.get(case.appeal_subject.decided_by)
        ),
        timeline=tuple(
            AdminTimelineEntryDto(
                entry.status.value,
                entry.occurred_at,
                None if entry.actor_staff_id is None else staff.get(entry.actor_staff_id),
            )
            for entry in case.timeline
        ),
        actions=admin_action_dtos(action_records, staff, refs, now),
        police_reports=tuple(
            AdminPoliceReportDto(report, staff[report.recorded_by])
            for report in case.police_reports
            if report.recorded_by in staff
        ),
        reporter_history=_history_dto(reporter_history, refs),
        target_owner_history=_history_dto(owner_history, refs),
    )


async def _history(
    cases: AdminCaseRepository, user_id: UUID | None, since: datetime, _kind: str
) -> AdminPartyHistoryRecord | None:
    if user_id is None:
        return None
    return await cases.party_history(user_id, since=since, exclude_actions_of=_NOT_PUNITIVE)


def _history_dto(
    history: AdminPartyHistoryRecord | None, refs: Mapping[UUID, PersonRefValue]
) -> AdminPartyHistoryDto | None:
    if history is None:
        return None
    items: tuple[AdminCaseListItemDto, ...] = tuple(
        admin_case_list_item(entry, refs) for entry in history.recent_cases
    )
    return AdminPartyHistoryDto(history, items)


async def _guidance(
    cases: AdminCaseRepository, case: AdminCaseDetailRecord, since: datetime
) -> AdminSeverityGuidanceDto:
    default = default_severity(case.category)
    count = 0
    if default is not None and case.target_owner_user_id is not None:
        count = await cases.count_same_level_actions(case.target_owner_user_id, default, since)
    return AdminSeverityGuidanceDto(default, count, suggested_severity(default, count))


def _images(
    media_ids: tuple[UUID, ...], images: Mapping[UUID, MediaImageValue]
) -> tuple[MediaImageValue, ...]:
    return tuple(images[media_id] for media_id in media_ids if media_id in images)
