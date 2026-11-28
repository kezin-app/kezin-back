from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

import pytest

from app.modules.users.domain.enums import DataExportStatus
from app.modules.users.domain.events import (
    USERS_EVENTS,
    export_expired_event,
    export_ready_event,
    export_requested_event,
)
from app.modules.users.domain.rules.data_export import (
    DOWNLOAD_URL_SECONDS,
    EXPORT_DUE_WORKING_DAYS,
    MAX_BUILD_ATTEMPTS,
    blocks_new_request,
    build_queueing_lock,
    build_retry_delay,
    current_status,
    export_object_key,
    is_link_expired,
    link_expires_at,
    next_request_available_at,
)
from tests.users.fakes import make_data_export

NOW = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)
USER_ID = UUID("11111111-1111-4111-8111-111111111111")
EXPORT_ID = UUID("22222222-2222-4222-8222-222222222222")


def test_the_contract_numbers() -> None:
    assert (EXPORT_DUE_WORKING_DAYS, DOWNLOAD_URL_SECONDS, MAX_BUILD_ATTEMPTS) == (15, 300, 10)
    assert next_request_available_at(NOW) == NOW + timedelta(hours=24)
    assert link_expires_at(NOW) == NOW + timedelta(days=7)


@pytest.mark.parametrize("status", list(DataExportStatus))
@pytest.mark.parametrize(
    ("age", "blocked"),
    [
        (timedelta(hours=3), True),
        (timedelta(hours=24) - timedelta(seconds=1), True),
        (timedelta(hours=24), False),
        (timedelta(hours=25), False),
    ],
)
def test_a_request_is_blocked_for_24_hours_whatever_the_status(
    status: DataExportStatus, age: timedelta, blocked: bool
) -> None:
    latest = make_data_export(status=status, requested_at=NOW - age)

    assert blocks_new_request(latest, NOW) is blocked


def test_nothing_blocks_the_first_request() -> None:
    assert blocks_new_request(None, NOW) is False


@pytest.mark.parametrize(
    ("status", "link_age", "expired"),
    [
        (DataExportStatus.PREPARING, None, False),
        (DataExportStatus.READY, timedelta(days=-1), False),
        (DataExportStatus.READY, timedelta(0), True),
        (DataExportStatus.READY, timedelta(days=1), True),
        (DataExportStatus.EXPIRED, timedelta(days=1), True),
        (DataExportStatus.EXPIRED, None, True),
    ],
)
def test_a_link_is_expired_from_the_moment_it_ends(
    status: DataExportStatus, link_age: timedelta | None, expired: bool
) -> None:
    export = make_data_export(
        status=status, link_expires_at=None if link_age is None else NOW - link_age
    )

    assert is_link_expired(export, NOW) is expired
    assert current_status(export, NOW) is (DataExportStatus.EXPIRED if expired else status)


def test_the_object_key_is_private_to_the_user_and_the_export() -> None:
    assert export_object_key(USER_ID, EXPORT_ID) == f"exports/{USER_ID}/{EXPORT_ID}.json"


def test_the_retry_delay_doubles_from_2_seconds_up_to_300() -> None:
    delays = [build_retry_delay(attempts).total_seconds() for attempts in range(1, 11)]

    assert delays == [2, 4, 8, 16, 32, 64, 128, 256, 300, 300]
    with pytest.raises(ValueError):
        build_retry_delay(0)


def test_the_queueing_lock_names_the_job_the_export_and_the_version() -> None:
    assert build_queueing_lock(EXPORT_ID, 3) == f"users.build_data_export:{EXPORT_ID}:3"


def test_the_export_events_carry_the_contract_payloads() -> None:
    export = replace(make_data_export(user_id=USER_ID, requested_at=NOW), due_on=date(2026, 12, 18))
    ready_at = NOW + timedelta(hours=1)

    requested = export_requested_event(export)
    ready = export_ready_event(export, ready_at=ready_at, link_expires_at=link_expires_at(ready_at))
    expired = export_expired_event(export, at=NOW + timedelta(days=8))

    assert (requested.name, requested.version, requested.aggregate_id) == (
        "users.export.requested",
        1,
        export.id,
    )
    assert requested.payload == {
        "export_id": export.id,
        "request_id": export.id,
        "user_id": USER_ID,
        "requested_at": NOW,
        "due_on": date(2026, 12, 18),
    }
    assert (ready.name, ready.version, ready.aggregate_id) == ("users.export.ready", 1, export.id)
    assert ready.payload == {
        "export_id": export.id,
        "request_id": export.id,
        "user_id": USER_ID,
        "ready_at": ready_at,
        "link_expires_at": ready_at + timedelta(days=7),
    }
    assert (expired.name, expired.version, expired.aggregate_id) == (
        "users.export.expired",
        1,
        export.id,
    )
    assert expired.payload == {
        "export_id": export.id,
        "request_id": export.id,
        "user_id": USER_ID,
        "at": NOW + timedelta(days=8),
    }
    registered = {(definition.name, definition.version) for definition in USERS_EVENTS}
    assert {
        ("users.export.requested", 1),
        ("users.export.ready", 1),
        ("users.export.expired", 1),
    } <= registered
