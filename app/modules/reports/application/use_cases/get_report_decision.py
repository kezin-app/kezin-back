from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.people import PersonReader
from app.common.localization.service import translate
from app.modules.reports.application.dto import CaseTargetDto, DecisionRuleDto, ReportDecisionDto
from app.modules.reports.application.mappers.target_title_mapper import localized_target_title
from app.modules.reports.domain.entities import DecisionRecord
from app.modules.reports.domain.enums import ActionType, TargetType
from app.modules.reports.domain.exceptions import ReportDecisionNotFoundError
from app.modules.reports.domain.interfaces.repositories import DecisionRepository
from app.modules.reports.domain.rules.decision_status import appeal_open, decision_status

_PERSON_TARGETS = frozenset({TargetType.USER, TargetType.AVATAR, TargetType.COVER_PHOTO})


class GetReportDecisionUseCase:
    """`reports_get_decision` (reports.yaml; BRQ-11 4.2, R3, R4, R10, A12, AC6, AC11; BRQ-02
    A16).

    Read only; allowed in a restricted session, so a suspended or banned account can read the
    decision and appeal (Q-REPORTS-6). Only the subject user of the action can read it; an
    action rejected by its owner, a restore, an approval or a lifted automated decision is not
    a decision for anyone. The notice states the rule and the facts the moderator wrote, never
    the reporter. One clock reading.
    """

    def __init__(
        self, decisions: DecisionRepository, people: PersonReader, clock: Clock = utc_now
    ) -> None:
        self._decisions = decisions
        self._people = people
        self._clock = clock

    async def execute(self, user_id: UUID, action_id: UUID) -> ReportDecisionDto:
        now = self._clock()
        record = await self._decisions.get_decision(user_id, action_id)
        if record is None:
            raise ReportDecisionNotFoundError
        status = decision_status(
            is_reverted=record.is_reverted,
            starts_at=record.starts_at,
            ends_at=record.ends_at,
            ended_emitted=record.ended,
            finalized=record.finalized,
            now=now,
        )
        can_appeal = appeal_open(
            appeal_until=record.appeal_until,
            is_reverted=record.is_reverted,
            has_appeal=record.appeal_case_id is not None,
            now=now,
        )
        return ReportDecisionDto(
            moderation_action_id=record.id,
            decision_type=record.action_type,
            title=_title(record),
            restriction_kind=record.restriction_kind,
            target=CaseTargetDto(record.target_type, record.target_id, await self._target(record)),
            rule=DecisionRuleDto(record.rule_code, _rule_title(record.rule_code)),
            facts=record.reason,
            decided_at=record.created_at,
            starts_at=record.starts_at,
            ends_at=record.ends_at,
            status=status.value,
            appeal_until=(
                record.appeal_until
                if record.appeal_until is not None and now < record.appeal_until
                else None
            ),
            can_appeal=can_appeal,
            appeal_case_id=record.appeal_case_id,
        )

    async def _target(self, record: DecisionRecord) -> str:
        if record.target_title is not None:
            return localized_target_title(record.target_type, record.target_title)
        if record.target_type in _PERSON_TARGETS:
            people = await self._people.get_person_refs([record.subject_user_id])
            person = people.get(record.subject_user_id)
            if person is not None:
                return translate("deleted_user") if person.is_deleted else person.display_name
        return translate("report_target_unknown")


def _title(record: DecisionRecord) -> str:
    if record.action_type is ActionType.HIDE_PROFILE_PHOTO:
        return translate(f"report_decision_title_hide_profile_photo_{record.target_type.value}")
    return translate(f"report_decision_type_{record.action_type.value}")


def _rule_title(rule_code: str) -> str:
    """P1-P19 are community rules, R1-R17 the report categories."""
    if rule_code.startswith("R"):
        return translate(f"report_category_{rule_code.lower()}")
    return translate(f"report_rule_{rule_code.lower()}")
