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
