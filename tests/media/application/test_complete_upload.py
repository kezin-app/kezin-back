import asyncio
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID, uuid4

import pytest

from app.common.events.envelope import DomainEvent
from app.common.exceptions.base import DependencyUnavailableError
from app.modules.media.application.use_cases.complete_upload import CompleteUploadUseCase
from app.modules.media.domain.entities import MediaRecord, ProcessedImage
from app.modules.media.domain.enums import ImagePurpose, MediaStatus, RejectionReason
from app.modules.media.domain.exceptions import (
    MediaNotFoundError,
    MediaTooLargeError,
    MediaUnreadableError,
    MediaUnsupportedFormatError,
    MediaUploadMissingError,
    UnreadableImage,
    UnsupportedImageFormat,
)
from tests.media.fakes import CDN, T0, SignerFake, record

MB = 1024 * 1024
PROCESSED = ProcessedImage(b"processed", "image/jpeg", 40, 30, "a" * 64)


@dataclass
class Journal:
    steps: list[str] = field(default_factory=list)


class Repository:
    def __init__(self, journal: Journal, row: MediaRecord | None) -> None:
        self.journal = journal
        self.row = row
        self.ready: dict[str, object] | None = None
        self.rejected: RejectionReason | None = None

    async def get_owned_for_update(self, media_id: UUID, owner_id: UUID) -> MediaRecord | None:
        row = self.row
        return (
            row
            if row is not None and row.id == media_id and row.owner_user_id == owner_id
            else None
        )

    async def mark_ready(
        self, media_id: UUID, *, image: ProcessedImage, object_key: str, ready_at: datetime
    ) -> None:
        self.journal.steps.append("mark_ready")
        self.ready = {"image": image, "key": object_key, "at": ready_at}

    async def mark_rejected(self, media_id: UUID, reason: RejectionReason) -> None:
        self.journal.steps.append("mark_rejected")
        self.rejected = reason


class Files:
    def __init__(self, journal: Journal, objects: dict[str, bytes]) -> None:
        self.journal = journal
        self.objects = dict(objects)
        self.delete_fails = False

    async def size_of(self, object_key: str) -> int | None:
        return len(self.objects[object_key]) if object_key in self.objects else None

    async def read(self, object_key: str, limit_bytes: int) -> bytes:
        return self.objects[object_key][:limit_bytes]

    async def write(self, object_key: str, body: bytes, content_type: str) -> None:
        self.journal.steps.append(f"write:{object_key.split('/')[0]}")
        self.objects[object_key] = body

    async def delete(self, object_key: str) -> None:
        self.journal.steps.append(f"delete:{object_key.split('/')[0]}")
        if self.delete_fails:
            raise DependencyUnavailableError("s3")
        self.objects.pop(object_key, None)


class Processor:
    def __init__(self, outcome: ProcessedImage | Exception = PROCESSED) -> None:
        self.outcome = outcome
        self.calls = 0

    def process(self, data: bytes) -> ProcessedImage:
        self.calls += 1
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


class Outbox:
    def __init__(self, journal: Journal) -> None:
        self.journal = journal
        self.events: list[DomainEvent] = []

    async def emit(self, event: DomainEvent) -> None:
        self.journal.steps.append("emit")
        self.events.append(event)


class Commits:
    def __init__(self, journal: Journal, *, failing: bool = False) -> None:
        self.journal = journal
        self.failing = failing

    async def commit(self) -> None:
        self.journal.steps.append("commit")
        if self.failing:
            raise RuntimeError("commit failed")


@dataclass
class Setup:
    use_case: CompleteUploadUseCase
    repository: Repository
    files: Files
    processor: Processor
    outbox: Outbox
    journal: Journal
    row: MediaRecord | None


def _setup(
    *,
    staged: bytes | None = b"x" * 100,
    outcome: ProcessedImage | Exception = PROCESSED,
    commit_fails: bool = False,
    **row_overrides: object,
) -> Setup:
    journal = Journal()
    overrides: dict[str, object] = {
        "status": MediaStatus.UPLOADING,
        "object_key": None,
        "width": None,
        "height": None,
        "staging_key": "staging/m1",
        **row_overrides,
    }
    row = record(**overrides)
    repository = Repository(journal, row)
    files = Files(journal, {} if staged is None else {"staging/m1": staged})
    processor = Processor(outcome)
    outbox = Outbox(journal)
    use_case = CompleteUploadUseCase(
        repository,
        files,
        processor,
        SignerFake(),
        outbox,  # type: ignore[arg-type]
        Commits(journal, failing=commit_fails),
        public_prefix="public",
        restricted_prefix="restricted",
        cdn_base_url=CDN,
        clock=lambda: T0,
    )
    return Setup(use_case, repository, files, processor, outbox, journal, row)


def _run(setup: Setup, user_id: UUID | None = None):  # type: ignore[no-untyped-def]
    row = setup.row
    assert row is not None
    return asyncio.run(
        setup.use_case.execute(media_id=row.id, user_id=user_id or row.owner_user_id)
    )


def test_a_valid_upload_becomes_ready_with_a_public_url_and_the_staging_file_goes() -> None:
    setup = _setup()

    dto = _run(setup)

    assert dto.status is MediaStatus.READY
    assert dto.image is not None and dto.image.url.startswith(f"{CDN}/public/avatar/")
    assert (dto.image.width, dto.image.height) == (40, 30)
    assert setup.repository.ready is not None and setup.repository.ready["at"] == T0
    assert setup.journal.steps == ["write:public", "mark_ready", "commit", "delete:staging"]
    assert "staging/m1" not in setup.files.objects


def test_report_evidence_is_written_under_the_restricted_prefix() -> None:
    setup = _setup(purpose=ImagePurpose.REPORT_EVIDENCE)

    dto = _run(setup)

    assert setup.journal.steps[0] == "write:restricted"
    assert dto.image is not None and dto.image.url.startswith(
        "https://signed.example.test/restricted/"
    )


def test_a_repeat_on_a_ready_object_is_returned_unchanged() -> None:
    setup = _setup(status=MediaStatus.READY, object_key="public/avatar/t.jpg", width=5, height=6)

    dto = _run(setup)

    assert dto.status is MediaStatus.READY and dto.image is not None
    assert setup.journal.steps == [] and setup.processor.calls == 0


@pytest.mark.parametrize("overrides", [{"status": MediaStatus.REJECTED}, {"file_deleted_at": T0}])
def test_a_rejected_or_purged_object_is_not_found(overrides: dict[str, object]) -> None:
    with pytest.raises(MediaNotFoundError):
        _run(_setup(**overrides))


def test_another_users_object_is_not_found() -> None:
    with pytest.raises(MediaNotFoundError):
        _run(_setup(), user_id=uuid4())


def test_completing_before_the_put_is_409_and_changes_nothing() -> None:
    setup = _setup(staged=None)

    with pytest.raises(MediaUploadMissingError):
        _run(setup)

    assert setup.journal.steps == [] and setup.repository.rejected is None


@pytest.mark.parametrize(
    ("setup_args", "reason", "error"),
    [
        ({"staged": b"x" * (10 * MB + 1)}, RejectionReason.TOO_LARGE, MediaTooLargeError),
        (
            {"staged": b"x" * (5 * MB + 1), "purpose": ImagePurpose.REPORT_EVIDENCE},
            RejectionReason.TOO_LARGE,
            MediaTooLargeError,
        ),
        (
            {"outcome": UnsupportedImageFormat()},
            RejectionReason.UNSUPPORTED_FORMAT,
            MediaUnsupportedFormatError,
        ),
        ({"outcome": UnreadableImage()}, RejectionReason.UNREADABLE, MediaUnreadableError),
    ],
)
def test_a_rejection_is_committed_with_its_event_before_the_error_is_raised(
    setup_args: dict[str, object], reason: RejectionReason, error: type[Exception]
) -> None:
    setup = _setup(**setup_args)  # type: ignore[arg-type]

    with pytest.raises(error):
        _run(setup)

    assert setup.repository.rejected is reason
    assert setup.journal.steps == ["mark_rejected", "emit", "commit", "delete:staging"]
    (event,) = setup.outbox.events
    assert event.name == "media.media.rejected"
    assert event.payload["reason_code"] == reason.value
    assert (
        event.payload["media_id"] == setup.row.id
        and event.payload["owner_id"] == setup.row.owner_user_id
    )  # type: ignore[union-attr]
    assert event.payload["purpose"] == setup.row.purpose.value  # type: ignore[union-attr]
    assert setup.repository.ready is None


def test_an_oversized_file_is_never_downloaded_or_decoded() -> None:
    setup = _setup(staged=b"x" * (10 * MB + 1))

    with pytest.raises(MediaTooLargeError):
        _run(setup)

    assert setup.processor.calls == 0


def test_a_failed_commit_deletes_the_processed_file_and_keeps_the_staging_one() -> None:
    setup = _setup(commit_fails=True)

    with pytest.raises(RuntimeError):
        _run(setup)

    assert setup.journal.steps == ["write:public", "mark_ready", "commit", "delete:public"]
    assert list(setup.files.objects) == ["staging/m1"]


def test_a_failed_staging_delete_does_not_fail_the_request() -> None:
    setup = _setup()
    setup.files.delete_fails = True

    dto = _run(setup)

    assert dto.status is MediaStatus.READY


def test_the_use_case_reads_the_clock_once() -> None:
    reads: list[int] = []
    setup = _setup()
    setup.use_case._clock = lambda: reads.append(1) or T0  # type: ignore[attr-defined, return-value]

    _run(setup)

    assert reads == [1]
