"""Season windows of nature places (BRQ-04 A19; Decision Q-PLACES-2)."""

from datetime import date, datetime, timedelta

from app.modules.places.domain.entities import SeasonWindow


def season_window(start: str | None, end: str | None) -> SeasonWindow | None:
    """A window with a missing bound is "no data"."""
    if start is None or end is None:
        return None
    return SeasonWindow(start, end)


def is_in_season(on_date: date, window: SeasonWindow) -> bool:
    """End inclusive; a start after the end crosses the year end (11-01 to 03-31)."""
    month_day = f"{on_date.month:02d}-{on_date.day:02d}"
    if window.start <= window.end:
        return window.start <= month_day <= window.end
    return month_day >= window.start or month_day <= window.end


def covered_dates(start: datetime, end: datetime) -> list[date]:
    """The local dates the interval touches; an end exactly at midnight does not touch its date."""
    last = (end - timedelta(microseconds=1)).date()
    first = start.date()
    return [first + timedelta(days=offset) for offset in range((last - first).days + 1)]
