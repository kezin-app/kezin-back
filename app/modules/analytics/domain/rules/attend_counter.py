from datetime import datetime
from uuid import UUID

from app.modules.analytics.domain.entities import DailyCounterKey
from app.modules.analytics.domain.enums import CounterName
from app.modules.analytics.domain.rules.almaty_day import almaty_day


def attend_counter_key(
    *, start_at: datetime, category_id: UUID, event_type: str
) -> DailyCounterKey:
    """The `attend` row of a participant Attendance Record (BRQ-14 A11; Q-ANALYTICS-1): booked on
    the Asia/Almaty day of the event start, with the event's category and type. The counter is
    server-side, so platform, app version and screen stay null (analytics.md §2.1)."""
    return DailyCounterKey(
        day=almaty_day(start_at),
        name=CounterName.ATTEND,
        category_id=category_id,
        event_type=event_type,
    )
