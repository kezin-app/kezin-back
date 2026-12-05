from app.common.clock import Clock, utc_now
from app.modules.analytics.application.dto import KzGuestEstimate, KzUserCountSummary
from app.modules.analytics.domain.interfaces.repositories import KzCountRepository
from app.modules.analytics.domain.rules.kz_counts import (
    ALERT_THRESHOLD,
    ROLLING_AVERAGE_ROWS,
    SUMMARY_MONTHS,
    VIEWS_PER_SESSION,
    analytics_day,
    average_count,
    is_threshold_exceeded,
    last_complete_month,
    month_bounds,
    shift_month,
)


class GetKzUserCountSummaryUseCase:
    """`admin_analytics_get_kz_user_count_summary` (analytics.admin.yaml; BRQ-13 S4 step 2, R9,
    A13, AC10; BRQ-14 R12; Q-ANALYTICS-4, Q-ANALYTICS-6). Roles: super_admin, admin.

    Reads only, on the request session. `last_month` is the calendar month before today's
    Asia/Almaty date (the clock is read once). Its daily average is the mean of its daily rows,
    computed from those rows (AC10); the guest estimate is the mean of the same rows' guest
    estimates, `None` when none of them has one. The 6-month average is the mean of
    `unique_users` of the monthly rows from five months before `last_month` to `last_month`;
    `months_included` is their number. The rolling average is the mean of the newest
    `ROLLING_AVERAGE_ROWS` daily rows, as the alert job computes it. Counts only: nothing here
    reads or returns a user identifier.
    """

    def __init__(self, counts: KzCountRepository, clock: Clock = utc_now) -> None:
        self._counts = counts
        self._clock = clock

    async def execute(self) -> KzUserCountSummary:
        last_month = last_complete_month(analytics_day(self._clock()))
        first_day, last_day = month_bounds(last_month)
        month_rows = await self._counts.list_daily(first_day, last_day)
        monthly_users = await self._counts.list_monthly_unique_users(
            shift_month(last_month, 1 - SUMMARY_MONTHS), last_month
        )
        latest = await self._counts.get_latest_daily()
        rolling = average_count(await self._counts.list_latest_daily_counts(ROLLING_AVERAGE_ROWS))
        guest_counts = [row.guest_estimate for row in month_rows if row.guest_estimate is not None]
        return KzUserCountSummary(
            last_month=last_month,
            average_daily_last_month=average_count([row.count for row in month_rows]),
            average_monthly_last_6_months=average_count(monthly_users),
            months_included=len(monthly_users),
            latest_day=None if latest is None else latest.day,
            latest_count=None if latest is None else latest.count,
            rolling_30_day_average=rolling,
            alert_threshold=ALERT_THRESHOLD,
            threshold_exceeded=is_threshold_exceeded(rolling),
            guest_estimate=(
                KzGuestEstimate(
                    average_daily_last_month=average_count(guest_counts),
                    views_per_session=VIEWS_PER_SESSION,
                )
                if guest_counts
                else None
            ),
            method_version="" if latest is None else latest.method_version,
        )
