from datetime import UTC, datetime

import pytest

from app.modules.reports.domain.enums import Severity
from app.modules.reports.domain.rules.retention import retention_until

CLOSED = datetime(2026, 11, 30, 10, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("severity", "permanent_ban", "expected"),
    [
        (Severity.S1, False, datetime(2029, 11, 30, 10, 0, tzinfo=UTC)),
        (Severity.S2, False, datetime(2029, 11, 30, 10, 0, tzinfo=UTC)),
        (Severity.S3, True, datetime(2029, 11, 30, 10, 0, tzinfo=UTC)),
        (Severity.S3, False, datetime(2027, 11, 30, 10, 0, tzinfo=UTC)),
        (Severity.S4, False, datetime(2027, 11, 30, 10, 0, tzinfo=UTC)),
        (None, False, datetime(2027, 11, 30, 10, 0, tzinfo=UTC)),
    ],
)
def test_retention_by_severity_and_permanent_ban(
    severity: Severity | None, permanent_ban: bool, expected: datetime
) -> None:
    assert retention_until(CLOSED, severity, permanent_ban=permanent_ban) == expected


def test_a_leap_day_moves_to_the_last_day_of_the_month() -> None:
    closed = datetime(2028, 2, 29, 9, 0, tzinfo=UTC)

    assert retention_until(closed, None) == datetime(2029, 2, 28, 9, 0, tzinfo=UTC)
