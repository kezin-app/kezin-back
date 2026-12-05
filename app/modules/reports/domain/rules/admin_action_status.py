"""The derived status of a moderation action (admin `AdminReportActionStatus`)."""

from datetime import datetime


def action_status(
    *, starts_at: datetime, ends_at: datetime | None, is_reverted: bool, now: datetime
) -> str:
    """`reverted` once a restore row reverts it, else `scheduled` before `starts_at`, `ended`
    from `ends_at`, otherwise `active`."""
    if is_reverted:
        return "reverted"
    if starts_at > now:
        return "scheduled"
    if ends_at is not None and ends_at <= now:
        return "ended"
    return "active"
