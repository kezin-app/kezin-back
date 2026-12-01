import asyncio
from collections.abc import Collection
from datetime import datetime
from uuid import UUID, uuid4

from app.common.events.envelope import DomainEvent
from app.common.events.jobs import JobRequest
from app.modules.media.application.dto import HideMedia, RemoveMedia, RestoreMedia
from app.modules.media.application.use_cases.hide_media import HideMediaUseCase
from app.modules.media.application.use_cases.release_case_media import ReleaseCaseMediaUseCase
from app.modules.media.application.use_cases.remove_media import RemoveMediaUseCase
from app.modules.media.application.use_cases.restore_media import RestoreMediaUseCase
from app.modules.media.domain.entities import MediaRecord
from app.modules.media.domain.enums import ImagePurpose, MediaVisibility
from tests.media.application.test_attach_media import AttachmentRepositoryFake
from tests.media.fakes import T0, record


class ModerationRepository:
    def __init__(self, row: MediaRecord | None) -> None:
        self.row = row
        self.hidden: list[tuple[UUID, datetime, datetime | None]] = []
        self.visible = 0
        self.removed = 0

    async def get_for_update(self, media_id: UUID) -> MediaRecord | None:
        return self.row if self.row is not None and self.row.id == media_id else None

    async def mark_hidden(
        self, media_id: UUID, *, action_id: UUID, hidden_at: datetime, retain_until: datetime | None
    ) -> None:
        self.hidden.append((action_id, hidden_at, retain_until))

    async def mark_visible(self, media_id: UUID) -> None:
        self.visible += 1

    async def mark_removed(self, media_id: UUID) -> None:
        self.removed += 1


class Outbox:
    def __init__(self) -> None:
        self.events: list[DomainEvent] = []
        self.jobs: list[JobRequest] = []

    async def emit(self, event: DomainEvent) -> None:
        self.events.append(event)

    async def request_job(self, request: JobRequest) -> UUID:
        self.jobs.append(request)
        return uuid4()


def test_a_hide_marks_the_object_emits_the_event_and_requests_the_move() -> None:
    row = record(purpose=ImagePurpose.COVER)
    repository, outbox = ModerationRepository(row), Outbox()
    action, until = uuid4(), T0.replace(day=20)

    done = asyncio.run(
        HideMediaUseCase(repository, outbox).execute(HideMedia(row.id, action, T0, until))  # type: ignore[arg-type]
    )

    assert done and repository.hidden == [(action, T0, until)]
    (event,) = outbox.events
    assert event.name == "media.media.hidden"
    assert event.payload == {
        "media_id": row.id,
        "owner_id": row.owner_user_id,
        "purpose": "cover",
        "action_id": action,
        "at": T0,
    }
    (job,) = outbox.jobs
    assert (job.job_name, dict(job.args)) == (
        "media.restrict_file",
        {"media_id": str(row.id), "mode": "restrict"},
    )


def test_a_hide_of_an_unknown_or_already_hidden_object_does_nothing() -> None:
    hidden = record(visibility=MediaVisibility.HIDDEN, hidden_by_action_id=uuid4())
    for row in (None, hidden, record(visibility=MediaVisibility.REMOVED)):
        repository, outbox = ModerationRepository(row), Outbox()
        media_id = row.id if row is not None else uuid4()
        done = asyncio.run(
            HideMediaUseCase(repository, outbox).execute(  # type: ignore[arg-type]
                HideMedia(media_id, uuid4(), T0, None)
            )
        )
        assert not done and repository.hidden == [] and outbox.events == [] and outbox.jobs == []


def test_only_the_reversal_of_the_hiding_action_restores() -> None:
    action = uuid4()
    row = record(visibility=MediaVisibility.HIDDEN, hidden_by_action_id=action)
    repository, outbox = ModerationRepository(row), Outbox()
    use_case = RestoreMediaUseCase(repository, outbox)  # type: ignore[arg-type]

    other = asyncio.run(use_case.execute(RestoreMedia(row.id, uuid4(), T0)))
    done = asyncio.run(use_case.execute(RestoreMedia(row.id, action, T0)))

    assert (other, done) == (False, True) and repository.visible == 1
    (event,) = outbox.events
    assert event.name == "media.media.restored" and event.payload["at"] == T0
    assert [dict(job.args)["mode"] for job in outbox.jobs] == ["restore"]


def test_a_restore_of_a_visible_object_does_nothing() -> None:
    row = record()
    repository, outbox = ModerationRepository(row), Outbox()

    done = asyncio.run(
        RestoreMediaUseCase(repository, outbox).execute(RestoreMedia(row.id, uuid4(), T0))  # type: ignore[arg-type]
    )

    assert not done and outbox.events == [] and repository.visible == 0


def test_finalize_removes_only_what_that_action_hid() -> None:
    action = uuid4()
    row = record(visibility=MediaVisibility.HIDDEN, hidden_by_action_id=action)
    repository = ModerationRepository(row)
    use_case = RemoveMediaUseCase(repository)  # type: ignore[arg-type]

    assert asyncio.run(use_case.execute(RemoveMedia(row.id, uuid4()))) is False
    assert asyncio.run(use_case.execute(RemoveMedia(row.id, action))) is True
    assert repository.removed == 1
    assert (
        asyncio.run(
            RemoveMediaUseCase(ModerationRepository(record())).execute(RemoveMedia(uuid4(), action))
        )
        is False
    )  # type: ignore[arg-type]


class CaseRepository(AttachmentRepositoryFake):
    def __init__(self, *records: MediaRecord) -> None:
        super().__init__(*records)
        self.released_modules: list[tuple[list[UUID], str]] = []
        self.cleared: list[list[UUID]] = []

    async def release_module(
        self, media_ids: Collection[UUID], owner_module: str, released_at: datetime
    ) -> int:
        self.released_modules.append((list(media_ids), owner_module))
        return len(media_ids)

    async def clear_retention(self, media_ids: Collection[UUID]) -> int:
        self.cleared.append(list(media_ids))
        return len(media_ids)


def test_a_purged_case_releases_reports_attachments_and_clears_retention() -> None:
    kept, other = record(), record()
    repository = CaseRepository(kept, other)

    changed = asyncio.run(
        ReleaseCaseMediaUseCase(repository, clock=lambda: T0).execute([kept.id, uuid4()])
    )

    assert changed == 1
    assert repository.released_modules == [([kept.id], "reports")]
    assert repository.cleared == [[kept.id]]
