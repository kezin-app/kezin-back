import asyncio
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from app.common.contracts.media import MediaImageValue
from app.common.contracts.people import PersonRefValue
from app.common.localization.service import reset_locale, set_locale
from app.modules.reports.application.use_cases.get_report_case import GetReportCaseUseCase
from app.modules.reports.domain.entities import (
    AppealSubjectRecord,
    CaseViewRecord,
    HistoryEntry,
)
from app.modules.reports.domain.enums import (
    AppealOutcome,
    AppealSubjectType,
    CaseKind,
    CaseOutcome,
    CaseStatus,
    Category,
    TargetType,
)
from app.modules.reports.domain.exceptions import ReportCaseNotFoundError

NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
USER = uuid4()
OWNER = uuid4()


def _record(**changes: object) -> CaseViewRecord:
    values: dict[str, object] = {
        "id": uuid4(),
        "case_number": "KZ-2026-000001",
        "kind": CaseKind.REPORT,
        "target_type": TargetType.USER,
        "target_id": OWNER,
        "target_owner_user_id": OWNER,
        "target_title": "Aigerim",
        "category": Category.R6,
        "description": "x" * 20,
        "evidence_media_ids": (),
        "happened_offline": False,
        "offline_date": None,
        "contact_allowed": True,
        "status": CaseStatus.RECEIVED,
        "created_at": NOW - timedelta(days=1),
        "due_at": NOW + timedelta(days=19),
        "review_due_at": None,
        "history": (HistoryEntry(CaseStatus.RECEIVED, NOW - timedelta(days=1)),),
        "reply_text": None,
        "replied_at": None,
        "outcome": None,
        "appeal_outcome": None,
        "appeal_until": None,
        "appeal_case_id": None,
        "appeal_of": None,
    }
    values.update(changes)
    return CaseViewRecord(**values)  # type: ignore[arg-type]


@dataclass
class FakeCases:
    record: CaseViewRecord | None

    async def get_own_case(self, user_id: UUID, case_id: UUID) -> CaseViewRecord | None:
        if self.record is not None and user_id == USER and case_id == self.record.id:
            return self.record
        return None


class FakePeople:
    def __init__(self, deleted: bool = False) -> None:
        self._deleted = deleted

    async def get_person_refs(self, user_ids: Collection[UUID]) -> Mapping[UUID, PersonRefValue]:
        return {
            user_id: PersonRefValue(user_id, "Aigerim", None, self._deleted, False)
            for user_id in user_ids
        }

    async def search_by_display_name(
        self, query: str, offset: int, limit: int
    ) -> tuple[Sequence[PersonRefValue], int]:
        return [], 0


class FakeMedia:
    def __init__(self, ready: set[UUID]) -> None:
        self._ready = ready

    async def get_images(self, media_ids: Collection[UUID]) -> Mapping[UUID, MediaImageValue]:
        return {
            m: MediaImageValue(m, f"https://img/{m}", None, 10, 10)
            for m in media_ids
            if m in self._ready
        }

    async def get_restricted_images(
        self, media_ids: Collection[UUID], ttl_seconds: int = 300
    ) -> Mapping[UUID, MediaImageValue]:
        return {}


def _run(
    record: CaseViewRecord | None,
    *,
    deleted: bool = False,
    ready: set[UUID] | None = None,
    locale: str = "en",
    case_id: UUID | None = None,
):
    use_case = GetReportCaseUseCase(
        FakeCases(record), FakePeople(deleted), FakeMedia(ready or set()), clock=lambda: NOW
    )
    token = set_locale(locale)
    try:
        target = case_id if case_id is not None else (record.id if record else uuid4())
        return asyncio.run(use_case.execute(USER, target))
    finally:
        reset_locale(token)


def test_a_received_report_shows_the_target_category_and_deadline() -> None:
    dto = _run(_record())

    assert dto.status == "received" and dto.can_appeal is False
    assert (dto.target.title, dto.category_label) == ("Aigerim", "Harassment or stalking")
    assert [entry.status for entry in dto.timeline] == ["received"]
    assert dto.reply is None and dto.appeal_until is None and dto.appeal_of is None


def test_another_users_or_unknown_case_is_not_found() -> None:
    record = _record()

    with pytest.raises(ReportCaseNotFoundError):
        _run(record, case_id=uuid4())
    with pytest.raises(ReportCaseNotFoundError):
        _run(None)


def test_an_answered_report_shows_the_outcome_and_opens_the_appeal_window() -> None:
    record = _record(
        status=CaseStatus.ANSWERED,
        history=(
            HistoryEntry(CaseStatus.RECEIVED, NOW - timedelta(days=3)),
            HistoryEntry(CaseStatus.TRIAGED, NOW - timedelta(days=2)),
            HistoryEntry(CaseStatus.DECIDED, NOW - timedelta(days=1)),
            HistoryEntry(CaseStatus.ANSWERED, NOW - timedelta(hours=1)),
        ),
        reply_text="We looked at it.",
        replied_at=NOW - timedelta(hours=1),
        outcome=CaseOutcome.ACTION_TAKEN,
        appeal_until=NOW + timedelta(days=14),
    )

    dto = _run(record)

    assert dto.status == "answered" and dto.can_appeal is True
    assert [entry.status for entry in dto.timeline] == ["received", "in_review", "answered"]
    assert dto.reply is not None and dto.reply.outcome is CaseOutcome.ACTION_TAKEN
    assert dto.reply.appeal_outcome is None
    assert dto.appeal_until == NOW + timedelta(days=14)


def test_an_appeal_filed_or_a_window_elapsed_cannot_be_appealed_again() -> None:
    answered = {
        "status": CaseStatus.ANSWERED,
        "reply_text": "r",
        "replied_at": NOW - timedelta(days=15),
        "outcome": CaseOutcome.NO_VIOLATION_FOUND,
    }

    elapsed = _run(_record(**answered, appeal_until=NOW - timedelta(days=1)))
    filed = _run(_record(**answered, appeal_until=NOW + timedelta(days=1), appeal_case_id=uuid4()))

    assert elapsed.can_appeal is False and filed.can_appeal is False
    assert filed.appeal_case_id is not None


def test_an_appeal_case_names_what_it_appeals_and_hides_the_window() -> None:
    subject = uuid4()
    record = _record(
        kind=CaseKind.APPEAL,
        category=Category.R15,
        status=CaseStatus.CLOSED,
        reply_text="Upheld.",
        replied_at=NOW,
        appeal_outcome=AppealOutcome.UPHELD,
        appeal_until=NOW + timedelta(days=14),
        appeal_of=AppealSubjectRecord(
            AppealSubjectType.AUTOMATED_DECISION, subject, None, "invitation_cooldown"
        ),
    )

    dto = _run(record)

    assert dto.appeal_until is None and dto.can_appeal is False
    assert dto.reply is not None and dto.reply.appeal_outcome is AppealOutcome.UPHELD
    assert dto.appeal_of is not None and dto.appeal_of.subject_id == subject
    assert dto.appeal_of.title == "Invitation pause"


def test_the_title_of_a_case_reply_appeal_carries_the_case_number() -> None:
    record = _record(
        kind=CaseKind.APPEAL,
        appeal_of=AppealSubjectRecord(
            AppealSubjectType.CASE_REPLY, uuid4(), "KZ-2026-000009", None
        ),
    )

    assert _run(record).appeal_of.title == "Case KZ-2026-000009"  # type: ignore[union-attr]


def test_a_deleted_account_and_the_platform_show_localized_titles() -> None:
    deleted = _run(_record(), deleted=True, locale="ru")
    platform = _run(
        _record(
            target_type=TargetType.PLATFORM,
            target_id=None,
            target_owner_user_id=None,
            target_title=None,
        )
    )

    assert deleted.target.title == "Удалённый пользователь"
    assert platform.target.title == "Kezin"


def test_evidence_that_is_not_visible_any_more_is_left_out() -> None:
    shown, hidden = uuid4(), uuid4()

    dto = _run(_record(evidence_media_ids=(shown, hidden)), ready={shown})

    assert [image.media_id for image in dto.evidence] == [shown]
