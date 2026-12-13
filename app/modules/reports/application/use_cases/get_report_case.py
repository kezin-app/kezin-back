from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.media import MediaReader
from app.common.contracts.people import PersonReader
from app.common.localization.service import translate
from app.modules.reports.application.dto import (
    AppealSubjectDto,
    CaseReplyDto,
    CaseTargetDto,
    CaseTimelineEntryDto,
    ReportCaseDto,
)
from app.modules.reports.application.mappers.target_title_mapper import localized_target_title
from app.modules.reports.domain.entities import AppealSubjectRecord, CaseViewRecord
from app.modules.reports.domain.enums import AppealSubjectType, CaseKind, TargetType
from app.modules.reports.domain.exceptions import ReportCaseNotFoundError
from app.modules.reports.domain.interfaces.repositories import CaseViewRepository
from app.modules.reports.domain.rules.reporter_view import (
    can_appeal,
    reporter_visible_status,
    visible_timeline,
)

PLATFORM_TITLE_KEY = "report_target_platform"
_PERSON_TARGETS = frozenset({TargetType.USER, TargetType.AVATAR, TargetType.COVER_PHOTO})


class GetReportCaseUseCase:
    """`reports_get_case` (reports.yaml; BRQ-11 S2, S4 step 2, R3, R4, A8, AC5, AC12).

    Read only; allowed in a restricted session. Only the caller's own `report` and `appeal`
    cases exist for the caller: any other id is REPORT_CASE_NOT_FOUND. The reporter learns the
    outcome of a report, never the sanction itself (A8), and the title of the target comes from
    the snapshot, so it shows after the target was removed (A7). One clock reading.
    """

    def __init__(
        self,
        cases: CaseViewRepository,
        people: PersonReader,
        media: MediaReader,
        clock: Clock = utc_now,
    ) -> None:
        self._cases = cases
        self._people = people
        self._media = media
        self._clock = clock

    async def execute(self, user_id: UUID, case_id: UUID) -> ReportCaseDto:
        now = self._clock()
        record = await self._cases.get_own_case(user_id, case_id)
        if record is None:
            raise ReportCaseNotFoundError
        images = await self._media.get_images(record.evidence_media_ids)
        evidence = tuple(
            images[media_id] for media_id in record.evidence_media_ids if media_id in images
        )
        is_appeal = record.kind is CaseKind.APPEAL
        appeal_until = None if is_appeal else record.appeal_until
        return ReportCaseDto(
            case_id=record.id,
            case_number=record.case_number,
            kind=record.kind,
            target=CaseTargetDto(record.target_type, record.target_id, await self._title(record)),
            category_code=record.category,
            category_label=translate(f"report_category_{record.category.value}"),
            description=record.description,
            evidence=evidence,
            happened_offline=record.happened_offline,
            offline_date=record.offline_date,
            contact_allowed=record.contact_allowed,
            status=reporter_visible_status(record.status),
            created_at=record.created_at,
            due_at=record.due_at,
            review_due_at=record.review_due_at,
            timeline=tuple(
                CaseTimelineEntryDto(status, occurred_at)
                for status, occurred_at in visible_timeline(
                    [(entry.status, entry.occurred_at) for entry in record.history]
                )
            ),
            reply=_reply(record),
            appeal_until=appeal_until,
            can_appeal=can_appeal(
                kind=record.kind,
                status=record.status,
                appeal_until=appeal_until,
                has_appeal=record.appeal_case_id is not None,
                now=now,
            ),
            appeal_case_id=record.appeal_case_id,
            appeal_of=None if record.appeal_of is None else _appeal_subject(record.appeal_of),
        )

    async def _title(self, record: CaseViewRecord) -> str:
        if record.target_type is TargetType.PLATFORM:
            return translate(PLATFORM_TITLE_KEY)
        if record.target_type in _PERSON_TARGETS and record.target_owner_user_id is not None:
            people = await self._people.get_person_refs([record.target_owner_user_id])
            owner = people.get(record.target_owner_user_id)
            if owner is not None and owner.is_deleted:
                return translate("deleted_user")
        if record.target_title:
            return localized_target_title(record.target_type, record.target_title)
        return translate(PLATFORM_TITLE_KEY)


def _reply(record: CaseViewRecord) -> CaseReplyDto | None:
    if record.reply_text is None or record.replied_at is None:
        return None
    return CaseReplyDto(
        text=record.reply_text,
        replied_at=record.replied_at,
        outcome=record.outcome,
        appeal_outcome=record.appeal_outcome,
    )


def _appeal_subject(subject: AppealSubjectRecord) -> AppealSubjectDto:
    if subject.subject_type is AppealSubjectType.CASE_REPLY:
        title = f"{translate('report_appeal_subject_case')} {subject.case_number or ''}".strip()
    elif subject.subject_type is AppealSubjectType.MODERATION_DECISION:
        title = translate(f"report_decision_type_{subject.decision_type}")
    else:
        title = translate(f"report_automated_decision_{subject.decision_type}")
    return AppealSubjectDto(subject.subject_type, subject.subject_id, title)
