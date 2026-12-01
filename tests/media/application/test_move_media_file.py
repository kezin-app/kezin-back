import asyncio
from uuid import UUID, uuid4

import pytest

from app.common.exceptions.base import DependencyUnavailableError
from app.modules.media.application.use_cases.move_media_file import MoveMediaFileUseCase
from app.modules.media.domain.entities import MediaRecord
from app.modules.media.domain.enums import ImagePurpose, MediaVisibility
from tests.media.fakes import T0, record


class Repository:
    def __init__(self, row: MediaRecord | None) -> None:
        self.row = row
        self.keys: list[str] = []

    async def get_for_update(self, media_id: UUID) -> MediaRecord | None:
        return self.row

    async def set_object_key(self, media_id: UUID, object_key: str) -> None:
        self.keys.append(object_key)


class Files:
    def __init__(self, objects: dict[str, bytes], steps: list[str]) -> None:
        self.objects = dict(objects)
        self.steps = steps
        self.delete_failures = 0

    async def size_of(self, object_key: str) -> int | None:
        return len(self.objects[object_key]) if object_key in self.objects else None

    async def read(self, object_key: str, limit_bytes: int) -> bytes:
        return self.objects[object_key]

    async def write(self, object_key: str, body: bytes, content_type: str) -> None:
        self.steps.append(f"write:{object_key.split('/')[0]}:{content_type}")
        self.objects[object_key] = body

    async def delete(self, object_key: str) -> None:
        self.steps.append(f"delete:{object_key.split('/')[0]}")
        self.objects.pop(object_key, None)


class Purger:
    def __init__(self, steps: list[str], *, failing: bool = False) -> None:
        self.steps = steps
        self.failing = failing

    async def purge(self, object_key: str) -> None:
        self.steps.append(f"purge:{object_key}")
        if self.failing:
            raise DependencyUnavailableError("cdn")


class Commits:
    def __init__(self, steps: list[str]) -> None:
        self.steps = steps

    async def commit(self) -> None:
        self.steps.append("commit")


def _run(row, objects, mode, *, purger_fails=False):  # type: ignore[no-untyped-def]
    steps: list[str] = []
    repository, files = Repository(row), Files(objects, steps)
    use_case = MoveMediaFileUseCase(
        repository,  # type: ignore[arg-type]
        files,
        Purger(steps, failing=purger_fails),
        Commits(steps),
        public_prefix="public",
        restricted_prefix="restricted",
    )
    try:
        moved = asyncio.run(use_case.execute(row.id if row else uuid4(), mode))
    except DependencyUnavailableError:
        moved = None
    return moved, repository, files, steps


def test_restrict_copies_deletes_purges_then_points_the_row_and_commits() -> None:
    row = record(
        visibility=MediaVisibility.HIDDEN,
        object_key="public/avatar/a.png",
        stored_content_type="image/png",
    )

    moved, repository, files, steps = _run(row, {"public/avatar/a.png": b"img"}, "restrict")

    target = f"restricted/{row.id}"
    assert moved is True and repository.keys == [target]
    assert steps == [
        "write:restricted:image/png",
        "delete:public",
        "purge:public/avatar/a.png",
        "commit",
    ]
    assert files.objects == {target: b"img"}


def test_restrict_skips_the_copy_when_the_restricted_file_exists_and_finishes() -> None:
    row = record(visibility=MediaVisibility.REMOVED, object_key="public/avatar/a.jpg")
    target = f"restricted/{row.id}"

    moved, repository, _, steps = _run(row, {target: b"img"}, "restrict")

    assert moved is True and repository.keys == [target]
    assert steps == ["delete:public", "purge:public/avatar/a.jpg", "commit"]


def test_a_failed_purge_commits_nothing_and_a_retry_finishes_the_same_way() -> None:
    row = record(visibility=MediaVisibility.HIDDEN, object_key="public/avatar/a.jpg")

    moved, repository, files, steps = _run(
        row, {"public/avatar/a.jpg": b"x"}, "restrict", purger_fails=True
    )

    assert moved is None and repository.keys == [] and "commit" not in steps
    retry_moved, retry_repository, _, retry_steps = _run(
        row, {f"restricted/{row.id}": b"x"}, "restrict"
    )
    assert retry_moved is True and retry_repository.keys == [f"restricted/{row.id}"]
    assert retry_steps[-1] == "commit"


def test_restrict_does_nothing_when_the_image_is_visible_again() -> None:
    row = record(object_key="public/avatar/a.jpg")

    moved, repository, files, steps = _run(row, {"public/avatar/a.jpg": b"x"}, "restrict")

    assert moved is False and steps == [] and repository.keys == []


@pytest.mark.parametrize(
    "overrides",
    [
        {"object_key": f"restricted/{uuid4()}", "visibility": MediaVisibility.HIDDEN},
        {"file_deleted_at": T0, "visibility": MediaVisibility.HIDDEN},
        {"object_key": None, "visibility": MediaVisibility.HIDDEN},
        {"purpose": ImagePurpose.REPORT_EVIDENCE, "visibility": MediaVisibility.HIDDEN},
    ],
)
def test_restrict_does_nothing_when_there_is_no_public_file_to_move(
    overrides: dict[str, object],
) -> None:
    row = record(**overrides)
    moved, _, _, steps = _run(row, {}, "restrict")
    assert moved is False and steps == []


def test_restore_writes_a_fresh_public_key_then_commits_then_deletes_the_restricted_file() -> None:
    row = record(
        object_key="restricted/placeholder",
        purpose=ImagePurpose.COVER,
        stored_content_type="image/jpeg",
    )
    source = "restricted/placeholder"

    moved, repository, files, steps = _run(row, {source: b"img"}, "restore")

    (new_key,) = repository.keys
    assert moved is True and new_key.startswith("public/cover/") and new_key.endswith(".jpg")
    assert steps == ["write:public:image/jpeg", "commit", "delete:restricted"]
    assert files.objects == {new_key: b"img"}


def test_restore_does_nothing_while_the_image_is_still_hidden() -> None:
    row = record(object_key="restricted/x", visibility=MediaVisibility.HIDDEN)
    moved, _, _, steps = _run(row, {"restricted/x": b"x"}, "restore")
    assert moved is False and steps == []


def test_an_unknown_mode_is_refused() -> None:
    row = record(visibility=MediaVisibility.HIDDEN)
    with pytest.raises(ValueError):
        _run(row, {}, "explode")


def test_a_missing_object_returns_false() -> None:
    steps: list[str] = []
    use_case = MoveMediaFileUseCase(
        Repository(None),  # type: ignore[arg-type]
        Files({}, steps),
        Purger(steps),
        Commits(steps),
        public_prefix="public",
        restricted_prefix="restricted",
    )
    assert asyncio.run(use_case.execute(uuid4(), "restrict")) is False
