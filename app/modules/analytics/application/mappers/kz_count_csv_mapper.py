import csv
import io
from collections.abc import Sequence

from app.modules.analytics.domain.entities import KzDailyCount

KZ_COUNT_CSV_HEADER = ("date", "count")


def kz_count_csv(rows: Sequence[KzDailyCount]) -> str:
    """The regulator CSV: a header row and one `date,count` row per day, nothing else (AC10)."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(KZ_COUNT_CSV_HEADER)
    writer.writerows((row.day.isoformat(), row.count) for row in rows)
    return buffer.getvalue()
