"""Weekly hours, dated exceptions and after-midnight tails (BRQ-04 S7.4, R14; Decision D-13).

Everything is local time (Asia/Almaty) and pure: the caller loads the values and converts
instants to local time.
"""

from collections.abc import Mapping, Sequence
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app.modules.places.domain.entities import DayHours, HoursException, Interval

LOCAL_ZONE = ZoneInfo("Asia/Almaty")
WEEKDAY_KEYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
MIDNIGHT = time(0, 0)

WeeklyHours = Mapping[int, tuple[Interval, ...]]
Span = tuple[datetime, datetime]


def parse_time(value: str) -> time:
    """`HH:MM`; `24:00` is read as midnight (the end of the day)."""
    if value == "24:00":
        return MIDNIGHT
    hours, minutes = value.split(":")
    return time(int(hours), int(minutes))


def parse_intervals(raw: Sequence[Mapping[str, str]]) -> tuple[Interval, ...]:
    return tuple(Interval(parse_time(item["opens"]), parse_time(item["closes"])) for item in raw)


def parse_weekly_hours(raw: Mapping[str, Any] | None) -> WeeklyHours | None:
    """The stored `opening_hours` object; null or empty means the place has no hours data."""
    if not raw:
        return None
    return {index: parse_intervals(raw.get(key) or ()) for index, key in enumerate(WEEKDAY_KEYS)}


def parse_exception(
    on_date: date,
    is_closed: bool,
    raw_intervals: Sequence[Mapping[str, str]],
    note: Mapping[str, str] | None,
) -> HoursException:
    intervals = () if is_closed else parse_intervals(raw_intervals)
    return HoursException(on_date, is_closed or not intervals, intervals, note)


def _source_intervals(
    on_date: date, weekly: WeeklyHours, exceptions: Mapping[date, HoursException]
) -> tuple[Interval, ...]:
    exception = exceptions.get(on_date)
    if exception is not None:
        return () if exception.is_closed else exception.intervals
    return weekly.get(on_date.weekday(), ())


def _crosses_midnight(interval: Interval) -> bool:
    return interval.closes <= interval.opens


def _span(on_date: date, interval: Interval) -> Span:
    start = datetime.combine(on_date, interval.opens)
    end_date = on_date + timedelta(days=1) if _crosses_midnight(interval) else on_date
    return start, datetime.combine(end_date, interval.closes)


def day_hours(
    on_date: date, weekly: WeeklyHours, exceptions: Mapping[date, HoursException]
) -> DayHours:
    """The intervals open on `on_date`. An exception replaces the whole date, tail included; a
    date without one also shows the tail of yesterday's intervals as `00:00`-`closes`."""
    exception = exceptions.get(on_date)
    own = list(_source_intervals(on_date, weekly, exceptions))
    if exception is None:
        previous = _source_intervals(on_date - timedelta(days=1), weekly, exceptions)
        own.extend(
            Interval(MIDNIGHT, interval.closes)
            for interval in previous
            if _crosses_midnight(interval) and interval.closes != MIDNIGHT
        )
    intervals = tuple(sorted(own, key=lambda item: (item.opens, item.closes)))
    return DayHours(
        on_date=on_date,
        is_closed=not intervals,
        intervals=intervals,
        is_exception=exception is not None,
        note=exception.note if exception is not None else None,
    )


def open_spans(
    first: date, last: date, weekly: WeeklyHours, exceptions: Mapping[date, HoursException]
) -> list[Span]:
    """Merged open spans that touch `first`..`last`. A span that runs past midnight is cut at
    midnight when the next date has an exception (the exception wins for the whole date)."""
    spans: list[Span] = []
    day = first - timedelta(days=1)
    while day <= last:
        for interval in _source_intervals(day, weekly, exceptions):
            start, end = _span(day, interval)
            next_day = day + timedelta(days=1)
            if end.date() > day and next_day in exceptions:
                end = datetime.combine(next_day, MIDNIGHT)
            if end > start:
                spans.append((start, end))
        day += timedelta(days=1)
    return _merge(spans)


def _merge(spans: list[Span]) -> list[Span]:
    merged: list[Span] = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def is_fully_open(
    start: datetime, end: datetime, weekly: WeeklyHours, exceptions: Mapping[date, HoursException]
) -> bool:
    """Every minute of the local interval `start`..`end` lies inside open spans."""
    spans = open_spans(start.date(), end.date(), weekly, exceptions)
    return any(span_start <= start and end <= span_end for span_start, span_end in spans)
