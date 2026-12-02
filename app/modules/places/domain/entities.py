from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, time


@dataclass(frozen=True, slots=True)
class Interval:
    """One opening interval in local time. `closes <= opens` means it ends after midnight, and
    equal values mean 24 hours; `24:00` is read as `00:00` of the next day."""

    opens: time
    closes: time


@dataclass(frozen=True, slots=True)
class HoursException:
    """A date whose hours replace the weekly hours entirely."""

    on_date: date
    is_closed: bool
    intervals: tuple[Interval, ...]
    note: Mapping[str, str] | None


@dataclass(frozen=True, slots=True)
class SeasonWindow:
    """`MM-DD` start and end, end inclusive; start after end crosses the year end."""

    start: str
    end: str


@dataclass(frozen=True, slots=True)
class DayHours:
    """What one date looks like: the intervals open on it (after-midnight tails included)."""

    on_date: date
    is_closed: bool
    intervals: tuple[Interval, ...]
    is_exception: bool
    note: Mapping[str, str] | None
