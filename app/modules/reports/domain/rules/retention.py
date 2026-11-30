"""Retention of a closed case (reports.md §2.1 `retention_until`; BRQ-11 R9; D-E10-3)."""

import calendar
from datetime import datetime

from app.modules.reports.domain.enums import Severity

SHORT_RETENTION_MONTHS = 12
LONG_RETENTION_MONTHS = 36
_LONG_SEVERITIES = frozenset({Severity.S1, Severity.S2})


def _add_months(moment: datetime, months: int) -> datetime:
    index = moment.month - 1 + months
    year, month = moment.year + index // 12, index % 12 + 1
    day = min(moment.day, calendar.monthrange(year, month)[1])
    return moment.replace(year=year, month=month, day=day)


def retention_months(severity: Severity | None, *, permanent_ban: bool = False) -> int:
    if permanent_ban or severity in _LONG_SEVERITIES:
        return LONG_RETENTION_MONTHS
    return SHORT_RETENTION_MONTHS


def retention_until(
    closed_at: datetime, severity: Severity | None, *, permanent_ban: bool = False
) -> datetime:
    return _add_months(closed_at, retention_months(severity, permanent_ban=permanent_ban))
