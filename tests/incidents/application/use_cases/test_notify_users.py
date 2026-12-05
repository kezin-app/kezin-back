"""`NotifyUsersUseCase` with in-memory doubles: the incident row is locked before anything is
decided, the writes run lock → send → notice → step → lifecycle → answer → audit → commit, the
clock is read once, a refused or failed notice writes nothing, and neither the texts nor the user
ids reach the audit entry or the log (story 23-5)."""

import asyncio
import logging
from collections.abc import Collection, Mapping, Sequence
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.modules.incidents.application.dto import NotifyUsersCommand
from app.modules.incidents.application.use_cases.notify_users import NotifyUsersUseCase
from app.modules.incidents.domain.entities import (
    Incident,
    IncidentStep,
    IncidentUserNotice,
    NewIncidentUserNotice,
    NoticeTexts,
)
from app.modules.incidents.domain.enums import (
    IncidentClassification,
    IncidentStatus,
    NoticeAudience,
    NoticeChannel,
)
from app.modules.incidents.domain.exceptions import (
    IncidentClosedError,
    IncidentNotFoundError,
    IncidentNoticeTextMissingError,
    IncidentStepOrderInvalidError,
)
from tests.incidents.application.use_cases.test_record_step import (
    NOW,
    AuditSpy,
    CredentialsFake,
    PeopleFake,
    UnitOfWorkSpy,
    _incident,
)

TEXTS = NoticeTexts(
    ru="Утечка данных, телефон +77001234567",
    kk="Деректердің жылыстауы",
    en="A data leak",
)


class IncidentRepositoryFake:
    def __init__(self, log: list[str], incident: Incident | None) -> None:
        self._log = log
        self.incident = incident
        self.steps: list[IncidentStep] = []
        self.notices: list[NewIncidentUserNotice] = []

    async def get_incident_for_update(self, incident_id: UUID) -> Incident | None:
        self._log.append("lock")
        return self.incident if self.incident and self.incident.id == incident_id else None

    async def get_incident(self, incident_id: UUID) -> Incident | None:
        self._log.append("read")
        return self.incident

    async def insert_user_notice(self, notice: NewIncidentUserNotice) -> None:
        self._log.append("notice")
        self.notices.append(notice)

    async def insert_step(self, step: IncidentStep) -> None:
        self._log.append(f"step:{step.kind.value}")
        self.steps.append(step)

    async def update_lifecycle(self, incident_id: UUID, **values: Any) -> None:
        self._log.append("lifecycle")
        assert self.incident is not None
        assert values["classification"] is None
        assert values["authority_notified_at"] is None
        self.incident = replace(
            self.incident,
            status=values["status"],
            users_notified_at=values["users_notified_at"],
        )

    async def list_steps(self, incident_id: UUID) -> Sequence[IncidentStep]:
        return list(self.steps)

    async def list_user_notices(self, incident_id: UUID) -> Sequence[IncidentUserNotice]:
        return [
            IncidentUserNotice(
                id=notice.id,
                incident_id=notice.incident_id,
                audience=notice.audience,
                recipients_count=notice.recipients_count,
                channels=notice.channels,
                sent_at=notice.sent_at,
                sent_by=notice.sent_by,
            )
            for notice in self.notices
        ]


class NoticeServiceSpy:
    def __init__(self, log: list[str], *, fail: bool = False, recipients: int = 7) -> None:
        self._log = log
        self._fail = fail
        self._recipients = recipients
        self.calls: list[dict[str, Any]] = []

    async def send(
        self,
        session: AsyncSession,
        incident_id: UUID,
        audience: str,
        user_ids: Sequence[UUID],
        channels: Collection[str],
        texts: Mapping[str, str],
    ) -> int:
        self._log.append("send")
        if self._fail:
            raise RuntimeError("notifications down")
        self.calls.append(
            {
                "incident_id": incident_id,
                "audience": audience,
                "user_ids": list(user_ids),
                "channels": list(channels),
                "texts": dict(texts),
            }
        )
        return self._recipients


class Harness:
    def __init__(
        self,
        incident: Incident | None,
        *,
        send_fails: bool = False,
        audit_fails: bool = False,
    ) -> None:
        self.log: list[str] = []
        self.incidents = IncidentRepositoryFake(self.log, incident)
        self.notices = NoticeServiceSpy(self.log, fail=send_fails)
        self.audit = AuditSpy(self.log, fail=audit_fails)
        self.clock_reads = 0

        def clock() -> datetime:
            self.clock_reads += 1
            return NOW

        self.use_case = NotifyUsersUseCase(
            cast(Any, self.incidents),
            cast(Any, self.notices),
            PeopleFake(),
            AdminAuditContext(
                service=cast(Any, self.audit),
                session_maker=cast(Any, None),
                credentials=cast(Any, CredentialsFake()),
            ),
            cast(AsyncSession, object()),
            UnitOfWorkSpy(self.log),
            clock=clock,
        )

    def run(
        self,
        *,
        audience: NoticeAudience = NoticeAudience.LISTED_USERS,
        user_ids: tuple[UUID, ...] | None = None,
        channels: tuple[NoticeChannel, ...] = (NoticeChannel.IN_APP, NoticeChannel.PUSH),
        texts: NoticeTexts = TEXTS,
        incident_id: UUID | None = None,
    ) -> Any:
        target = incident_id or (self.incidents.incident.id if self.incidents.incident else uuid4())
        if user_ids is None:
            user_ids = (uuid4(), uuid4()) if audience is NoticeAudience.LISTED_USERS else ()
        command = NotifyUsersCommand(
            audience=audience, user_ids=user_ids, channels=channels, texts=texts
        )
        return asyncio.run(self.use_case.execute(_principal(), target, command))


def _principal() -> StaffPrincipal:
    return StaffPrincipal(uuid4(), uuid4(), StaffRole.ADMIN, 1)


def _contained(**overrides: Any) -> Incident:
    return _incident(status=IncidentStatus.CONTAINED, **overrides)


def test_the_notice_locks_first_sends_then_writes_and_audits_last(
    caplog: pytest.LogCaptureFixture,
) -> None:
    harness = Harness(_contained())
    user_ids = (uuid4(), uuid4())
    caplog.set_level(logging.DEBUG)

    result = harness.run(user_ids=user_ids)

    assert harness.log == [
        "lock",
        "send",
        "notice",
        "step:notify_users",
        "lifecycle",
        "read",
        "audit",
        "commit",
    ]
    assert harness.clock_reads == 1
    assert result.status is IncidentStatus.USERS_NOTIFIED
    assert result.users_notified_at == NOW
    [call] = harness.notices.calls
    assert call["audience"] == "listed_users"
    assert call["user_ids"] == list(user_ids)
    assert call["channels"] == ["in_app", "push"]
    assert call["texts"] == {"ru": TEXTS.ru, "kk": TEXTS.kk, "en": TEXTS.en}
    [notice] = harness.incidents.notices
    assert notice.recipients_count == 7
    assert notice.user_ids == user_ids
    assert notice.texts == TEXTS
    assert notice.sent_at == NOW
    [step] = harness.incidents.steps
    assert (step.done_at, step.recorded_at, step.note) == (NOW, NOW, None)
    [notice_dto] = result.user_notices
    assert notice_dto.recipients_count == 7
    [action] = harness.audit.actions
    assert action.action == "incidents.incident.notify_users"
    assert action.details is not None
    assert action.details["recipients_count"] == 7
    assert action.details["channels"] == ["in_app", "push"]
    assert action.details["status"] == "users_notified"
    for secret in (TEXTS.ru, TEXTS.kk, TEXTS.en, *(str(user_id) for user_id in user_ids)):
        assert secret not in repr(action)
        assert secret not in caplog.text


def test_after_the_authority_the_status_moves_to_users_notified() -> None:
    harness = Harness(
        _incident(
            status=IncidentStatus.AUTHORITY_NOTIFIED,
            classification=IncidentClassification.PERSONAL_DATA_BREACH,
            authority_notified_at=NOW - timedelta(hours=1),
        )
    )

    result = harness.run(audience=NoticeAudience.ALL_ACTIVE_USERS)

    assert result.status is IncidentStatus.USERS_NOTIFIED
    assert harness.notices.calls[0]["audience"] == "all_active_users"
    assert harness.notices.calls[0]["user_ids"] == []
    assert harness.incidents.notices[0].user_ids == ()


def test_sms_is_passed_only_when_chosen() -> None:
    harness = Harness(_contained())

    harness.run(channels=(NoticeChannel.IN_APP, NoticeChannel.PUSH, NoticeChannel.SMS))

    assert harness.notices.calls[0]["channels"] == ["in_app", "push", "sms"]


@pytest.mark.parametrize(
    ("incident", "error"),
    [
        (_incident(), IncidentStepOrderInvalidError),
        (
            _incident(status=IncidentStatus.USERS_NOTIFIED, users_notified_at=NOW),
            IncidentStepOrderInvalidError,
        ),
        (
            _incident(
                status=IncidentStatus.REMEDIATED,
                classification=IncidentClassification.NOT_PERSONAL_DATA_BREACH,
            ),
            IncidentStepOrderInvalidError,
        ),
        (
            _incident(status=IncidentStatus.CLOSED, closed_at=NOW, closed_by=uuid4()),
            IncidentClosedError,
        ),
    ],
)
def test_a_refused_notice_sends_and_writes_nothing(
    incident: Incident, error: type[Exception]
) -> None:
    harness = Harness(incident)

    with pytest.raises(error):
        harness.run()

    assert harness.log == ["lock", "rollback"]


@pytest.mark.parametrize(
    ("audience", "user_ids", "texts"),
    [
        (NoticeAudience.LISTED_USERS, (uuid4(),), replace(TEXTS, kk=" ")),
        (NoticeAudience.ALL_ACTIVE_USERS, (), replace(TEXTS, en="")),
        (NoticeAudience.LISTED_USERS, (), TEXTS),
    ],
)
def test_missing_content_sends_and_writes_nothing(
    audience: NoticeAudience, user_ids: tuple[UUID, ...], texts: NoticeTexts
) -> None:
    harness = Harness(_contained())

    with pytest.raises(IncidentNoticeTextMissingError):
        harness.run(audience=audience, user_ids=user_ids, texts=texts)

    assert harness.log == ["lock", "rollback"]


def test_an_unknown_incident_is_not_found() -> None:
    harness = Harness(_contained())

    with pytest.raises(IncidentNotFoundError):
        harness.run(incident_id=uuid4())

    assert harness.log == ["lock", "rollback"]


def test_a_failing_port_leaves_no_notice_and_no_step() -> None:
    harness = Harness(_contained(), send_fails=True)

    with pytest.raises(RuntimeError):
        harness.run()

    assert harness.log == ["lock", "send", "rollback"]
    assert harness.incidents.notices == []
    assert harness.incidents.steps == []


def test_a_failing_audit_rolls_the_notice_back() -> None:
    harness = Harness(_contained(), audit_fails=True)

    with pytest.raises(RuntimeError):
        harness.run()

    assert harness.log[-2:] == ["audit", "rollback"]
