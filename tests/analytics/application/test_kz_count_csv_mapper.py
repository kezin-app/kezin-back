from datetime import date

from app.modules.analytics.application.mappers.kz_count_csv_mapper import kz_count_csv
from app.modules.analytics.domain.entities import KzDailyCount


def test_the_csv_holds_a_header_and_date_count_rows_only() -> None:
    rows = [
        KzDailyCount(date(2026, 11, 1), 10, guest_estimate=4, method_version="auth-activity-v1"),
        KzDailyCount(date(2026, 11, 2), 0, guest_estimate=None, method_version="auth-activity-v1"),
    ]

    assert kz_count_csv(rows) == "date,count\n2026-11-01,10\n2026-11-02,0\n"
    assert kz_count_csv([]) == "date,count\n"
