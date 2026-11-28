import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from app.modules.users.application.dto import DataExportDownloadDto
from app.modules.users.application.use_cases.get_data_export_download import (
    GetDataExportDownloadUseCase,
)
from app.modules.users.domain.entities import DataExport
from app.modules.users.domain.enums import DataExportStatus
from app.modules.users.domain.exceptions import (
    DataExportExpiredError,
    DataExportFileMissingError,
    DataExportNotFoundError,
    DataExportNotReadyError,
)
from tests.users.fakes import DataExportRepositoryFake, DataExportStorageFake, make_data_export

NOW = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)
USER_ID = uuid4()
OBJECT_KEY = "exports/user/export.json"


def _ready(*, ready_for: timedelta, user_id: UUID = USER_ID) -> DataExport:
    ready_at = NOW - ready_for
    return make_data_export(
        user_id=user_id,
        status=DataExportStatus.READY,
        ready_at=ready_at,
        link_expires_at=ready_at + timedelta(days=7),
        object_key=OBJECT_KEY,
        size_bytes=2048,
    )


def _download(
    export: DataExport, storage: DataExportStorageFake, *, user_id: UUID = USER_ID
) -> DataExportDownloadDto:
    use_case = GetDataExportDownloadUseCase(
        DataExportRepositoryFake(export), storage, clock=lambda: NOW
    )
    return asyncio.run(use_case.execute(user_id, export.id))


def test_a_ready_export_gets_a_url_valid_for_five_minutes() -> None:
    storage = DataExportStorageFake()

    dto = _download(_ready(ready_for=timedelta(days=6, hours=23)), storage)

    assert storage.presigned == [(OBJECT_KEY, 300)]
    assert dto.url.startswith("https://store.example.test/exports/user/export.json")
    assert (dto.url_expires_at, dto.size_bytes) == (NOW + timedelta(minutes=5), 2048)


@pytest.mark.parametrize(
    ("link_left", "seconds"),
    [
        (timedelta(seconds=301), 300),
        (timedelta(seconds=300), 300),
        (timedelta(seconds=299, milliseconds=900), 299),
        (timedelta(seconds=100), 100),
        (timedelta(seconds=1), 1),
        (timedelta(milliseconds=500), 1),
    ],
)
def test_the_url_never_outlives_the_link(link_left: timedelta, seconds: int) -> None:
    storage = DataExportStorageFake()
    ready_at = NOW - timedelta(days=7) + link_left
    export = make_data_export(
        user_id=USER_ID,
        status=DataExportStatus.READY,
        ready_at=ready_at,
        link_expires_at=NOW + link_left,
        object_key=OBJECT_KEY,
        size_bytes=2048,
    )

    _download(export, storage)

    assert storage.presigned == [(OBJECT_KEY, seconds)]


def test_a_link_that_ends_this_instant_is_expired() -> None:
    export = make_data_export(
        user_id=USER_ID,
        status=DataExportStatus.READY,
        ready_at=NOW - timedelta(days=7),
        link_expires_at=NOW,
        object_key=OBJECT_KEY,
        size_bytes=2048,
    )

    with pytest.raises(DataExportExpiredError):
        _download(export, DataExportStorageFake())


def test_a_preparing_export_is_not_ready() -> None:
    storage = DataExportStorageFake()

    with pytest.raises(DataExportNotReadyError):
        _download(make_data_export(user_id=USER_ID), storage)

    assert storage.presigned == []


@pytest.mark.parametrize("ready_for", [timedelta(days=7), timedelta(days=8)])
def test_a_ready_export_past_its_link_is_expired(ready_for: timedelta) -> None:
    storage = DataExportStorageFake()

    with pytest.raises(DataExportExpiredError):
        _download(_ready(ready_for=ready_for), storage)

    assert storage.presigned == []


def test_an_expired_export_is_expired() -> None:
    export = make_data_export(
        user_id=USER_ID,
        status=DataExportStatus.EXPIRED,
        ready_at=NOW - timedelta(days=9),
        link_expires_at=NOW - timedelta(days=2),
    )

    with pytest.raises(DataExportExpiredError):
        _download(export, DataExportStorageFake())


@pytest.mark.parametrize(
    "status", [DataExportStatus.PREPARING, DataExportStatus.READY, DataExportStatus.EXPIRED]
)
def test_another_users_export_is_not_found_whatever_its_status(status: DataExportStatus) -> None:
    storage = DataExportStorageFake()
    export = make_data_export(
        status=status,
        ready_at=NOW,
        link_expires_at=NOW + timedelta(days=7),
        object_key=OBJECT_KEY,
        size_bytes=1,
    )

    with pytest.raises(DataExportNotFoundError):
        _download(export, storage)

    assert storage.presigned == []


def test_an_unknown_export_is_not_found() -> None:
    use_case = GetDataExportDownloadUseCase(
        DataExportRepositoryFake(), DataExportStorageFake(), clock=lambda: NOW
    )

    with pytest.raises(DataExportNotFoundError):
        asyncio.run(use_case.execute(USER_ID, uuid4()))


def test_a_ready_export_without_its_file_is_a_defect() -> None:
    export = make_data_export(
        user_id=USER_ID,
        status=DataExportStatus.READY,
        ready_at=NOW,
        link_expires_at=NOW + timedelta(days=7),
    )

    with pytest.raises(DataExportFileMissingError):
        _download(export, DataExportStorageFake())
