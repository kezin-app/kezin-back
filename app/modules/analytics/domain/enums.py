from enum import StrEnum


class CounterName(StrEnum):
    """Counter names of `analytics_daily_counters.name` (analytics.md §2.1)."""

    SCREEN_VIEW = "screen_view"
    EVENT_VIEW = "event_view"
    JOIN = "join"
    CONFIRM = "confirm"
    ATTEND = "attend"
    CREATE = "create"
    PUBLISH = "publish"
    REPORT = "report"
    SHARE_OPENED = "share_opened"


class CounterPlatform(StrEnum):
    IOS = "ios"
    ANDROID = "android"
    WEB = "web"


class EventType(StrEnum):
    PUBLIC = "public"
    PRIVATE = "private"


class AlertKind(StrEnum):
    DAILY_USERS_80000 = "daily_users_80000"


class MetricRecordingStatus(StrEnum):
    """`analytics_event_metrics.recording_status`, copied from attendances (BRQ-06 4.6)."""

    PENDING = "pending"
    RECORDED = "recorded"
    NOT_RECORDED = "not_recorded"


class MetricsExportBlock(StrEnum):
    """The `block` of `admin_analytics_export_metrics` (analytics.admin.yaml)."""

    WEEKLY = "weekly"
    EVENTS = "events"
