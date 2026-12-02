import asyncio
from datetime import timedelta
from uuid import UUID

import pytest

from app.common.exceptions.base import DependencyUnavailableError
from app.modules.media.application.use_cases.purge_abandoned_upload import (
    PurgeAbandonedUploadUseCase,
)
from app.modules.media.application.use_cases.purge_orphan import PurgeOrphanUseCase
from app.modules.media.application.use_cases.purge_removed import PurgeRemovedUseCase
from tests.media.fakes import T0, record


class Objects:
    def __init__(self, row, steps: list[str]) -> None:  # type: ignore[no-untyped-def]
        self.row = row
        self.steps = steps

    async def get_for_update(self, media_id: UUID):  # type: ignore[no-untyped-def]
        return self.row

    async def mark_file_deleted(self, media_id: UUID, deleted_at) -> None:  # type: ignore[no-untyped-def]
        self.steps.append("mark")


class Purge:
    def __init__(self, steps: list[str], *, matches: bool = True) -> None:
        self.steps = steps
        self.matches = matches
        self.asked: list[UUID | None] = []

    async def _find(self, media_id: UUID | None) -> list[UUID]:
        self.asked.append(media_id)
        return [media_id] if self.matches and media_id else []

    async def find_abandoned(self, before, limit, media_id=None):  # type: ignore[no-untyped-def]
        return await self._find(media_id)

    async def find_orphans(self, now, orphan_before, limit, media_id=None):  # type: ignore[no-untyped-def]
        return await self._find(media_id)

    async def find_removed(self, now, limit, media_id=None):  # type: ignore[no-untyped-def]
        return await self._find(media_id)

    async def delete_row(self, media_id: UUID) -> None:
        self.steps.append("delete_row")


class Files:
    def __init__(self, steps: list[str], *, failing: bool = False) -> None:
        self.steps = steps
        self.failing = failing

    async def delete(self, object_key: str) -> None:
        self.steps.append(f"delete:{object_key}")
        if self.failing:
            raise DependencyUnavailableError("s3")


def _abandoned(row, *, matches=True, failing=False):  # type: ignore[no-untyped-def]
    steps: list[str] = []
    use_case = PurgeAbandonedUploadUseCase(
        Objects(row, steps), Purge(steps, matches=matches), Files(steps, failing=failing)
    )  # type: ignore[arg-type]
    try:
        done = asyncio.run(use_case.execute(row.id, T0))
    except DependencyUnavailableError:
        done = None
    return done, steps


def test_an_abandoned_upload_loses_its_staging_file_then_its_row() -> None:
    done, steps = _abandoned(record(staging_key="staging/m"))
    assert done is True and steps == ["delete:staging/m", "delete_row"]


def test_an_abandoned_upload_that_completed_meanwhile_is_left_alone() -> None:
    done, steps = _abandoned(record(), matches=False)
    assert done is False and steps == []


def test_a_failed_file_delete_keeps_the_row_for_the_next_run() -> None:
    done, steps = _abandoned(record(staging_key="staging/m"), failing=True)
    assert done is None and "delete_row" not in steps


def test_the_predicate_is_read_again_for_the_locked_row() -> None:
    row = record()
    steps: list[str] = []
    purge = Purge(steps)
    asyncio.run(
        PurgeAbandonedUploadUseCase(Objects(row, steps), purge, Files(steps)).execute(row.id, T0)  # type: ignore[arg-type]
    )
    assert purge.asked == [row.id]


@pytest.mark.parametrize("use_case_name", ["orphan", "removed"])
def test_orphans_and_removed_images_lose_their_files_before_the_mark(use_case_name: str) -> None:
    row = record(object_key="public/avatar/a.jpg", staging_key="staging/a")
    steps: list[str] = []
    objects, purge, files = Objects(row, steps), Purge(steps), Files(steps)
    if use_case_name == "orphan":
        done = asyncio.run(
            PurgeOrphanUseCase(objects, purge, files).execute(row.id, T0, T0 - timedelta(hours=24))  # type: ignore[arg-type]
        )
    else:
        done = asyncio.run(PurgeRemovedUseCase(objects, purge, files).execute(row.id, T0))  # type: ignore[arg-type]
    assert done is True
    assert steps == ["delete:public/avatar/a.jpg", "delete:staging/a", "mark"]


@pytest.mark.parametrize("use_case_name", ["orphan", "removed"])
def test_a_row_that_no_longer_qualifies_or_a_failing_delete_marks_nothing(
    use_case_name: str,
) -> None:
    for matches, failing in ((False, False), (True, True)):
        row = record(object_key="public/avatar/a.jpg")
        steps: list[str] = []
        objects, purge, files = (
            Objects(row, steps),
            Purge(steps, matches=matches),
            Files(steps, failing=failing),
        )
        use_case: PurgeOrphanUseCase | PurgeRemovedUseCase = (
            PurgeOrphanUseCase(objects, purge, files)  # type: ignore[arg-type]
            if use_case_name == "orphan"
            else PurgeRemovedUseCase(objects, purge, files)  # type: ignore[arg-type]
        )
        try:
            if isinstance(use_case, PurgeOrphanUseCase):
                asyncio.run(use_case.execute(row.id, T0, T0))
            else:
                asyncio.run(use_case.execute(row.id, T0))
        except DependencyUnavailableError:
            pass
        assert "mark" not in steps
