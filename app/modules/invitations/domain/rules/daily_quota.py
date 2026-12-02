"""The daily invitation limit: 30 per sender per Asia/Almaty day (BRQ-07 R5, A5;
Q-INVITATIONS-3)."""

from datetime import date, datetime, time, timedelta

from app.modules.invitations.domain.rules.almaty_time import ALMATY, almaty_date

DAILY_LIMIT = 30


def sender_local_date(now: datetime) -> date:
    return almaty_date(now)


def next_reset(now: datetime) -> datetime:
    """The next Almaty midnight, in UTC."""
    tomorrow = almaty_date(now) + timedelta(days=1)
    return datetime.combine(tomorrow, time.min, tzinfo=ALMATY).astimezone(now.tzinfo)


def remaining(sent_today: int) -> int:
    return max(DAILY_LIMIT - sent_today, 0)


def exceeds_limit(*, sent_today: int, batch_size: int) -> bool:
    """A batch that does not fit in what remains is refused whole (D-I4)."""
    return sent_today + batch_size > DAILY_LIMIT
