"""The data export rules (users.md §2.8, §3, §7; BRQ-02 S6, A10, A12, R8, AC10; Q-USERS-8;
D-11).

One request per 24 hours: a request within 24 hours of the latest one gets that export back.
The file is due 15 working days after the request and its link lasts 7 days from `ready`; a
download URL lasts 5 minutes. The build job counts its own attempts and backs off like the
worker's retries (2 s doubling, capped at 300 s, 10 attempts).
"""

from datetime import datetime, timedelta
from typing import Final
from uuid import UUID

from app.modules.users.domain.entities import DataExport
from app.modules.users.domain.enums import DataExportStatus

EXPORT_REQUEST_INTERVAL: Final = timedelta(hours=24)
EXPORT_DUE_WORKING_DAYS: Final = 15
# A staff-run export (a data-subject request) is due 10 working days after its execution
# (BRQ-13 R8; Q-USERS-8; DEC-C9).
STAFF_EXPORT_DUE_WORKING_DAYS: Final = 10
EXPORT_LINK_LIFETIME: Final = timedelta(days=7)
DOWNLOAD_URL_SECONDS: Final = 300
EXPORT_CONTENT_TYPE: Final = "application/json"
MAX_BUILD_ATTEMPTS: Final = 10
BUILD_RETRY_BASE_SECONDS: Final = 2.0
BUILD_RETRY_MAX_SECONDS: Final = 300.0
BUILD_DATA_EXPORT_JOB_NAME: Final = "users.build_data_export"
USERS_SECTION: Final = "users"


def next_request_available_at(requested_at: datetime) -> datetime:
    return requested_at + EXPORT_REQUEST_INTERVAL


def blocks_new_request(latest: DataExport | None, now: datetime) -> bool:
    """True while the latest export was requested less than 24 hours ago, whatever its
    status."""
    return latest is not None and now < next_request_available_at(latest.requested_at)


def link_expires_at(ready_at: datetime) -> datetime:
    return ready_at + EXPORT_LINK_LIFETIME


def is_link_expired(export: DataExport, now: datetime) -> bool:
    """An `expired` export, or a `ready` one whose link has ended although the hourly job has
    not expired it yet."""
    if export.status is DataExportStatus.EXPIRED:
        return True
    return (
        export.status is DataExportStatus.READY
        and export.link_expires_at is not None
        and export.link_expires_at <= now
    )


def download_url_seconds(link_expires_at: datetime, now: datetime) -> int:
    """The lifetime of a download URL: 300 seconds, but never past the end of the 7-day link
    (at least 1 second, the shortest a URL can be signed for)."""
    return max(1, min(DOWNLOAD_URL_SECONDS, int((link_expires_at - now).total_seconds())))


def current_status(export: DataExport, now: datetime) -> DataExportStatus:
    """The status a client is shown: `expired` as soon as the link has ended."""
    return DataExportStatus.EXPIRED if is_link_expired(export, now) else export.status


def export_object_key(user_id: UUID, export_id: UUID) -> str:
    return f"exports/{user_id}/{export_id}.json"


def build_retry_delay(attempts: int) -> timedelta:
    """The wait before the next build after `attempts` failed ones: 2 s, 4 s, 8 s, ... capped
    at 300 s."""
    if attempts < 1:
        raise ValueError("attempts must be at least 1")
    seconds = min(BUILD_RETRY_BASE_SECONDS * 2 ** (attempts - 1), BUILD_RETRY_MAX_SECONDS)
    return timedelta(seconds=seconds)


FIRST_BUILD_LOCK_VERSION: Final = 1


def build_queueing_lock(export_id: UUID, version: int) -> str:
    """`<module>.<job>:<entity_id>:<version>`: version 1 for the request, then the number of
    the next attempt (`attempts + 1`) for each retry, so a retry never repeats the lock of the
    run that requests it."""
    return f"{BUILD_DATA_EXPORT_JOB_NAME}:{export_id}:{version}"
