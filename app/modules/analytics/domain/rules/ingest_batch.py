"""Whole-batch rules of `analytics_ingest_events` (BRQ-14 S4 steps 2-3, A10; analytics.yaml)."""

import re
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.modules.analytics.domain.entities import (
    CounterIncrement,
    CounterOccurrence,
    DailyCounterKey,
)
from app.modules.analytics.domain.enums import CounterName, CounterPlatform
from app.modules.analytics.domain.exceptions import AnalyticsBatchInvalidError

ALMATY = ZoneInfo("Asia/Almaty")
MAX_HOUR_AGE = timedelta(hours=48)
INGEST_LIMIT = 60  # batches per source address and rolling minute (analytics.yaml, D-26)
INGEST_WINDOW = timedelta(minutes=1)
# `analytics_daily_counters.app_version` is varchar(20); ASCII digits only, unlike the header's `\d`.
APP_VERSION_MAX_LENGTH = 20
_APP_VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")


def current_hour(now: datetime) -> datetime:
    return now.astimezone(UTC).replace(minute=0, second=0, microsecond=0)


def almaty_day(hour: datetime) -> date:
    return hour.astimezone(ALMATY).date()


def counter_sort_key(key: DailyCounterKey) -> tuple[str, ...]:
    """A total order over keys with nullable dimensions (nulls as the index's coalesce values), so
    concurrent writers lock the counter rows in the same order and cannot deadlock."""
    return (
        key.day.isoformat(),
        key.name.value,
        key.platform or "",
        key.app_version or "",
        key.screen or "",
        str(key.category_id) if key.category_id else "",
        key.event_type or "",
    )


def validate_occurrence(index: int, item: CounterOccurrence, now: datetime) -> None:
    """Raise for the first broken rule of one item; the caller checks every item before writing.

    `hour` is the start of a UTC hour, not after the current hour and not older than 48 hours
    before it; `screen` is set only for `screen_view`.
    """
    hour = item.hour.astimezone(UTC) if item.hour.tzinfo is not None else None
    if hour is None or hour.minute or hour.second or hour.microsecond:
        raise AnalyticsBatchInvalidError(f"events.{index}.hour")
    latest = current_hour(now)
    if hour > latest or hour < latest - MAX_HOUR_AGE:
        raise AnalyticsBatchInvalidError(f"events.{index}.hour")
    if item.screen is not None and item.name is not CounterName.SCREEN_VIEW:
        raise AnalyticsBatchInvalidError(f"events.{index}.screen")


def aggregate_batch(
    items: Sequence[CounterOccurrence],
    *,
    platform: CounterPlatform | None,
    app_version: str | None,
    now: datetime,
) -> list[CounterIncrement]:
    """Validate the whole batch, then sum counts per counter row, sorted by
    `counter_sort_key`.

    `attend` never comes from a client (Q-ANALYTICS-1).
    """
    if app_version is not None and (
        len(app_version) > APP_VERSION_MAX_LENGTH or not _APP_VERSION.fullmatch(app_version)
    ):
        raise AnalyticsBatchInvalidError("X-App-Version")
    for index, item in enumerate(items):
        if item.name is CounterName.ATTEND:
            raise AnalyticsBatchInvalidError(f"events.{index}.name")
        validate_occurrence(index, item, now)
    totals: dict[DailyCounterKey, int] = {}
    for item in items:
        key = DailyCounterKey(
            day=almaty_day(item.hour),
            name=item.name,
            platform=platform.value if platform else None,
            app_version=app_version,
            screen=item.screen,
            category_id=item.category_id,
            event_type=item.event_type.value if item.event_type else None,
        )
        totals[key] = totals.get(key, 0) + item.count
    return [
        CounterIncrement(key=key, count=count)
        for key, count in sorted(totals.items(), key=lambda entry: counter_sort_key(entry[0]))
    ]
