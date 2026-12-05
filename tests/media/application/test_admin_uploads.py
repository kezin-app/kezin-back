"""`AdminCreateUploadUseCase` and `AdminCompleteUploadUseCase` (story 8-11): place photos only,
the uploader only, and the audit entry recorded last before each commit."""

import asyncio
from collections.abc import Mapping, Sequence
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.common.admin.audit import AdminAuditContext
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.contracts.staff_credentials import StaffAccountState
from app.modules.media.application.dto import CreateUploadCommand
from app.modules.media.application.use_cases.admin_complete_upload import (
    AdminCompleteUploadUseCase,
)
from app.modules.media.application.use_cases.admin_create_upload import AdminCreateUploadUseCase
from app.modules.media.domain.enums import ImagePurpose, MediaStatus
from app.modules.media.domain.exceptions import (
    MediaNotFoundError,
    MediaPurposeNotAllowedError,
    MediaTooLargeError,
    MediaUnreadableError,
    MediaUnsupportedFormatError,
    UnreadableImage,
)
from tests.media.application.test_complete_upload import _setup
from tests.media.application.test_create_upload import AddingRepository, RecordingSigner
from tests.media.fakes import T0

MB = 1024 * 1024
STAFF = StaffPrincipal(uuid4(), uuid4(), StaffRole.MODERATOR, 1)


class Log:
    def __init__(self) -> None:
        self.steps: list[str] = []
        self.entries: list[Any] = []


class AuditService:
    def __init__(self, log: Log) -> None:
        self.log = log

    async def record_action(self, session: Any, entry: Any) -> UUID:
        self.log.steps.append("audit")
        self.log.entries.append(entry)
        return uuid4()


class Credentials:
    async def get_staff_accounts(self, ids: Sequence[UUID]) -> Mapping[UUID, StaffAccountState]:
        return {STAFF.user_id: StaffAccountState("s@example.test", "active", False, None)}


class Commits:
    def __init__(self, log: Log) -> None:
        self.log = log

    async def commit(self) -> None:
        self.log.steps.append("commit")


def _audit(log: Log) -> AdminAuditContext:
    return AdminAuditContext(
        service=AuditService(log),  # type: ignore[arg-type]
        session_maker=None,  # type: ignore[arg-type]
        credentials=Credentials(),  # type: ignore[arg-type]
    )


def _create(command: CreateUploadCommand) -> tuple[Log, AddingRepository, Any]:
    log, repository = Log(), AddingRepository()
    use_case = AdminCreateUploadUseCase(
        repository,
        RecordingSigner(),
        _audit(log),
        None,  # type: ignore[arg-type]
        Commits(log),
        "staging",
        clock=lambda: T0,
    )
    return log, repository, asyncio.run(use_case.execute(STAFF, command))


def test_a_reservation_is_owned_by_the_staff_user_and_audited_before_the_commit() -> None:
    log, repository, result = _create(
        CreateUploadCommand(ImagePurpose.PLACE_PHOTO, "image/png", 2 * MB)
    )

    (added,) = repository.added
    assert (added.id, added.owner_user_id, added.purpose) == (
        result.media_id,
        STAFF.user_id,
        ImagePurpose.PLACE_PHOTO,
    )
    assert log.steps == ["audit", "commit"]
    (entry,) = log.entries
    assert (entry.action, entry.module, entry.object_type, entry.object_id) == (
        "media.place_photo.reserved",
        "media",
        "media",
        result.media_id,
    )
    assert entry.details == {"size_bytes": 2 * MB, "content_type": "image/png"}
    assert entry.actor.actor_id == STAFF.user_id


@pytest.mark.parametrize(
    ("command", "error"),
    [
        (CreateUploadCommand(ImagePurpose.AVATAR, "image/jpeg", MB), MediaPurposeNotAllowedError),
        (
            CreateUploadCommand(ImagePurpose.PLACE_PHOTO, "image/gif", MB),
            MediaUnsupportedFormatError,
        ),
        (CreateUploadCommand(ImagePurpose.PLACE_PHOTO, "image/jpeg", 11 * MB), MediaTooLargeError),
    ],
)
def test_a_refused_reservation_writes_and_audits_nothing(
    command: CreateUploadCommand, error: type[Exception]
) -> None:
    with pytest.raises(error):
        _create(command)


def _complete(**row_overrides: object) -> tuple[Log, Any, AdminCompleteUploadUseCase]:
    setup = _setup(
        purpose=row_overrides.pop("purpose", ImagePurpose.PLACE_PHOTO),
        owner_user_id=STAFF.user_id,
        declared_size_bytes=100,
        **row_overrides,
    )
    log = Log()
    setup.journal.steps = log.steps  # one journal for the media steps and the audit
    return log, setup, AdminCompleteUploadUseCase(setup.use_case, _audit(log), None)  # type: ignore[arg-type]


def test_a_completed_place_photo_is_audited_between_mark_ready_and_the_commit() -> None:
    log, setup, use_case = _complete()

    dto = asyncio.run(use_case.execute(STAFF, setup.row.id))

    assert dto.status is MediaStatus.READY
    assert log.steps == ["write:public", "mark_ready", "audit", "commit", "delete:staging"]
    (entry,) = log.entries
    assert entry.action == "media.place_photo.completed"
    assert entry.details == {"size_bytes": 100, "content_type": "image/jpeg"}


def test_a_rejection_is_audited_in_its_own_commit() -> None:
    log, setup, use_case = _complete(outcome=UnreadableImage())

    with pytest.raises(MediaUnreadableError):
        asyncio.run(use_case.execute(STAFF, setup.row.id))

    assert log.steps == ["mark_rejected", "emit", "audit", "commit", "delete:staging"]
    assert log.entries[0].details == {"size_bytes": 100, "content_type": None}


def test_a_repeat_on_a_ready_photo_adds_no_entry() -> None:
    log, setup, use_case = _complete(
        status=MediaStatus.READY, object_key="public/place_photo/t.jpg", width=5, height=6
    )

    asyncio.run(use_case.execute(STAFF, setup.row.id))

    assert log.steps == [] and log.entries == []


def test_another_purpose_of_the_same_owner_is_not_found() -> None:
    log, setup, use_case = _complete(purpose=ImagePurpose.AVATAR)

    with pytest.raises(MediaNotFoundError):
        asyncio.run(use_case.execute(STAFF, setup.row.id))

    assert log.steps == []
