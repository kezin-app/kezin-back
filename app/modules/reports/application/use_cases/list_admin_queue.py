from collections.abc import Mapping
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import AccountReader
from app.common.contracts.people import PersonReader, PersonRefValue
from app.common.localization.service import translate
from app.common.pagination.schemas import SortingMethod
from app.modules.reports.application.dto import AdminQueueItemDto, AdminQueuePageDto
from app.modules.reports.application.mappers.admin_deadlines_mapper import admin_deadlines
from app.modules.reports.application.mappers.target_title_mapper import localized_target_title
from app.modules.reports.application.operations.load_staff_refs_operation import load_staff_refs
from app.modules.reports.domain.entities import AdminQueueEntry, AdminQueueFilter
from app.modules.reports.domain.enums import QueueItemKind, TargetType
from app.modules.reports.domain.interfaces.repositories import AdminQueueRepository

PLATFORM_TITLE_KEY = "report_target_platform"
INVITATION_FILE_TITLE_KEY = "report_invitation_file_title"


class ListAdminQueueUseCase:
    """`admin_reports_list_queue` (reports.admin.yaml; BRQ-13 S1 steps 1-2, S9 step 1, R1, A2,
    A3, AC1-AC3, AC20).

    Roles: super_admin, admin, moderator, support. One item per open case; cases grouped on one
    target and one-tap invitation reports show as one item with the nearest legal deadline of
    their members. Sort keys `legal_due_at`, `target_due_at`, `created_at`, `severity`. Reads
    only; one clock reading for the overdue flags.
    """

    def __init__(
        self,
        queue: AdminQueueRepository,
        people: PersonReader,
        accounts: AccountReader,
        clock: Clock = utc_now,
    ) -> None:
        self._queue = queue
        self._people = people
        self._accounts = accounts
        self._clock = clock

    async def execute(
        self,
        filters: AdminQueueFilter,
        *,
        offset: int,
        limit: int,
        sort_key: str,
        sorting_method: SortingMethod,
    ) -> AdminQueuePageDto:
        now = self._clock()
        entries, total = await self._queue.list_queue(
            filters,
            now=now,
            offset=offset,
            limit=limit,
            sort_key=sort_key,
            sorting_method=sorting_method,
        )
        staff = await load_staff_refs(
            self._people, self._accounts, [entry.assignee_staff_id for entry in entries]
        )
        subjects = await self._people.get_person_refs(
            {
                entry.subject_user_id
                for entry in entries
                if entry.item_kind is QueueItemKind.INVITATION_FILE
                and entry.subject_user_id is not None
            }
        )
        items = tuple(
            AdminQueueItemDto(
                item_kind=entry.item_kind,
                case_id=entry.case_id,
                case_group_id=entry.case_group_id,
                case_number=entry.case_number,
                case_kind=entry.case_kind,
                title=self._title(entry, subjects),
                target_type=entry.target_type,
                category=entry.category,
                severity=entry.severity,
                status=entry.status.value,
                reports_count=entry.reports_count,
                review_reasons=entry.review_reasons,
                deadlines=admin_deadlines(
                    created_at=entry.created_at,
                    legal_due_at=entry.legal_due_at,
                    target_due_at=entry.target_due_at,
                    triage_due_at=entry.triage_due_at,
                    deadline_alerted_at=entry.deadline_alerted_at,
                    overdue_at=entry.overdue_at,
                    now=now,
                ),
                assignee=(
                    None if entry.assignee_staff_id is None else staff.get(entry.assignee_staff_id)
                ),
            )
            for entry in entries
        )
        return AdminQueuePageDto(items=items, total_items=total)

    @staticmethod
    def _title(entry: AdminQueueEntry, subjects: Mapping[UUID, PersonRefValue]) -> str:
        if entry.item_kind is QueueItemKind.INVITATION_FILE:
            sender = subjects.get(entry.subject_user_id) if entry.subject_user_id else None
            name = (
                translate("deleted_user")
                if sender is None or sender.is_deleted
                else sender.display_name
            )
            return translate(INVITATION_FILE_TITLE_KEY).format(name=name)[:200]
        if entry.title:
            return localized_target_title(entry.target_type, entry.title)[:200]
        if entry.target_type is TargetType.PLATFORM:
            return translate(PLATFORM_TITLE_KEY)
        return entry.case_number or ""
