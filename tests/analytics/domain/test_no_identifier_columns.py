"""Analytics holds counts only (BRQ-14 R10, AC10): no table of the module has a column that could
identify a user, a device, an install, an address, a phone, a name or a place."""

from app.core.database import Base, load_model_metadata

_IDENTIFIER_WORDS = frozenset(
    {
        "user",
        "device",
        "install",
        "advertising",
        "ip",
        "address",
        "phone",
        "name",
        "lat",
        "lng",
        "lon",
        "latitude",
        "longitude",
        "session",
        "token",
    }
)
# `name` of `analytics_daily_counters` is the counter name (screen_view, join, ...), a closed enum.
_ALLOWED = {("analytics_daily_counters", "name")}


def test_no_analytics_table_has_an_identifier_like_column() -> None:
    load_model_metadata()
    offenders = [
        f"{table.name}.{column.name}"
        for table in Base.metadata.tables.values()
        if table.name.startswith("analytics_")
        for column in table.columns
        if _IDENTIFIER_WORDS & set(column.name.split("_"))
        and (table.name, column.name) not in _ALLOWED
    ]

    assert offenders == []


def test_the_module_owns_exactly_the_seven_analytics_tables() -> None:
    load_model_metadata()

    assert {name for name in Base.metadata.tables if name.startswith("analytics_")} == {
        "analytics_daily_counters",
        "analytics_event_metrics",
        "analytics_weekly_metrics",
        "analytics_metrics_state",
        "analytics_kz_daily_counts",
        "analytics_kz_monthly_counts",
        "analytics_threshold_alerts",
    }
