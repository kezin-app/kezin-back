import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.modules.users.application.use_cases.get_data_export import GetDataExportUseCase
from app.modules.users.domain.enums import DataExportStatus
from app.modules.users.domain.exceptions import DataExportNotFoundError
from tests.users.fakes import DataExportRepositoryFake, make_data_export

NOW = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)
USER_ID = uuid4()


def _get(exports: DataExportRepositoryFake, user_id, export_id):
    return asyncio.run(GetDataExportUseCase(exports, clock=lambda: NOW).execute(user_id, export_id))


def test_the_owner_reads_the_export() -> None:
    ready_at = NOW - timedelta(days=1)
    export = make_data_export(
        user_id=USER_ID,
        status=DataExportStatus.READY,
        requested_at=NOW - timedelta(days=2),
        ready_at=ready_at,
        link_expires_at=ready_at + timedelta(days=7),
        object_key="exports/a/b.json",
        size_bytes=10,
    )

    dto = _get(DataExportRepositoryFake(export), USER_ID, export.id)

    assert (dto.export_id, dto.status, dto.requested_at, dto.due_on) == (
        export.id,
        DataExportStatus.READY,
        export.requested_at,
        export.due_on,
    )
    assert (dto.ready_at, dto.link_expires_at) == (ready_at, ready_at + timedelta(days=7))
    assert dto.next_request_available_at == export.requested_at + timedelta(hours=24)


def test_a_ready_export_past_its_link_is_shown_as_expired() -> None:
    export = make_data_export(
        user_id=USER_ID,
        status=DataExportStatus.READY,
        ready_at=NOW - timedelta(days=8),
        link_expires_at=NOW - timedelta(days=1),
    )

    assert _get(DataExportRepositoryFake(export), USER_ID, export.id).status is (
        DataExportStatus.EXPIRED
    )


def test_an_unknown_export_and_another_users_export_are_not_found() -> None:
    other = make_data_export()
    exports = DataExportRepositoryFake(other)

    with pytest.raises(DataExportNotFoundError):
        _get(exports, USER_ID, uuid4())
    with pytest.raises(DataExportNotFoundError):
        _get(exports, USER_ID, other.id)
