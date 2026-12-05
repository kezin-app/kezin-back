from collections.abc import Mapping, Sequence
from datetime import datetime
from uuid import UUID

from app.common.contracts.accounts import AccountReader
from app.common.contracts.event_facts import EventReader, EventRefValue
from app.common.contracts.invitation_files import InvitationAdminReader
from app.common.contracts.people import PersonReader, PersonRefValue
from app.modules.reports.application.dto import (
    InvitationCooldownDto,
    InvitationFileDto,
    InvitationFileReportDto,
    SenderHistoryDto,
)
from app.modules.reports.application.mappers.admin_action_mapper import admin_action_dtos
from app.modules.reports.application.mappers.staff_ref_mapper import staff_refs
from app.modules.reports.domain.entities import InvitationFileReportRecord
from app.modules.reports.domain.exceptions import AdminReportFileNotFoundError
from app.modules.reports.domain.interfaces.repositories import InvitationFileRepository
from app.modules.reports.domain.rules.invitation_files import cooldown_view, is_file_overdue

EARLIER_RESTRICTIONS_LIMIT = 50


async def build_invitation_file(
    group_id: UUID,
    *,
    files: InvitationFileRepository,
    invitations: InvitationAdminReader,
    events: EventReader,
    people: PersonReader,
    accounts: AccountReader,
    now: datetime,
) -> InvitationFileDto:
    """The staff view of a file (BRQ-13 S9 step 2, R15, AC20): the sender, the sender's invitation
    history from invitations with the cooldowns and earlier restrictions reports holds, and every
    report with its own deadline. Reads only (ADMIN_REPORT_FILE_NOT_FOUND)."""
    file = await files.get_file(group_id)
    if file is None:
        raise AdminReportFileNotFoundError
    sender_id = file.sender_user_id
    reports = await files.list_reports(group_id)
    restrictions = await files.list_restrictions(sender_id, EARLIER_RESTRICTIONS_LIMIT)
    staff_ids = {item.actor_staff_id for item in restrictions if item.actor_staff_id}
    reporter_ids = {report.reporter_user_id for report in reports if report.reporter_user_id}
    refs = await people.get_person_refs(reporter_ids | staff_ids | {sender_id})
    summaries = await accounts.get_account_summaries(staff_ids) if staff_ids else {}
    history = await invitations.get_sender_history(sender_id)
    cooldowns = []
    for cooldown in await files.list_cooldowns(sender_id):
        view = cooldown_view(cooldown, now)
        cooldowns.append(
            InvitationCooldownDto(
                cooldown_id=cooldown.id,
                source=cooldown.source,
                is_active=view.is_active,
                applied_at=cooldown.applied_at,
                until=view.until,
            )
        )
    event_refs = await _event_refs(reports, invitations, events)
    return InvitationFileDto(
        file=file,
        sender=refs.get(sender_id) or _unknown_person(sender_id),
        is_overdue=is_file_overdue(reports, now),
        reports=tuple(
            InvitationFileReportDto(
                report=report,
                reporter=(
                    None if report.reporter_user_id is None else refs.get(report.reporter_user_id)
                ),
                event=event_refs.get(report.invitation_id),
            )
            for report in reports
        ),
        sender_history=SenderHistoryDto(
            sent_total=history.sent_total,
            sent_last_30_days=history.sent_last_30_days,
            reported_last_30_days=history.reported_last_30_days,
            cooldowns=tuple(cooldowns),
        ),
        earlier_restrictions=admin_action_dtos(
            restrictions, staff_refs(staff_ids, refs, summaries), refs, now
        ),
    )


async def _event_refs(
    reports: Sequence[InvitationFileReportRecord],
    invitations: InvitationAdminReader,
    events: EventReader,
) -> Mapping[UUID, EventRefValue]:
    """The event of each reported invitation, keyed by invitation id; an invitation or event
    that is gone has none."""
    event_of: dict[UUID, UUID] = {}
    for invitation_id in {report.invitation_id for report in reports}:
        facts = await invitations.get_invitation(invitation_id)
        if facts is not None:
            event_of[invitation_id] = facts.event_id
    if not event_of:
        return {}
    found = await events.get_events(sorted(set(event_of.values())))
    return {
        invitation_id: EventRefValue(
            event_id=event.event_id,
            title=event.title,
            type=event.type,
            state=event.state,
            start_at=event.start_at,
            end_at=event.end_at,
        )
        for invitation_id, event_id in event_of.items()
        if (event := found.get(event_id)) is not None
    }


def _unknown_person(user_id: UUID) -> PersonRefValue:
    """A sender users no longer knows is shown as a deleted user."""
    return PersonRefValue(
        user_id=user_id, display_name="", avatar=None, is_deleted=True, is_commercial=False
    )
