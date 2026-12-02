"""Availability of a place for an interval (BRQ-04 A19, R14, AC17; Decisions D-13, G4).

Informational only: a place without data answers `unknown`, never `open`.
"""

from collections.abc import Mapping
from datetime import date, datetime

from app.common.contracts.place_catalog import PlaceAvailabilityStatus
from app.modules.places.domain.entities import HoursException, SeasonWindow
from app.modules.places.domain.rules.opening_hours import WeeklyHours, is_fully_open
from app.modules.places.domain.rules.season import covered_dates, is_in_season


def venue_availability(
    start: datetime,
    end: datetime,
    weekly: WeeklyHours | None,
    exceptions: Mapping[date, HoursException],
) -> PlaceAvailabilityStatus:
    if weekly is None:
        return PlaceAvailabilityStatus.UNKNOWN
    if is_fully_open(start, end, weekly, exceptions):
        return PlaceAvailabilityStatus.OPEN
    return PlaceAvailabilityStatus.CLOSED


def nature_availability(
    start: datetime, end: datetime, window: SeasonWindow | None
) -> PlaceAvailabilityStatus:
    if window is None:
        return PlaceAvailabilityStatus.UNKNOWN
    if all(is_in_season(day, window) for day in covered_dates(start, end)):
        return PlaceAvailabilityStatus.OPEN
    return PlaceAvailabilityStatus.CLOSED_FOR_SEASON
