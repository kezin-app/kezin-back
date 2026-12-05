import logging
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import date
from typing import Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import StaffRole
from app.common.contracts.active_users import ActiveUserCountReader
from app.common.contracts.staff_alerts import StaffAlertService
from app.modules.analytics.application.dto import KzCountsRun
from app.modules.analytics.domain.entities import KzDailyCount
from app.modules.analytics.domain.enums import AlertKind
from app.modules.analytics.domain.interfaces.repositories import KzCountRepository, UnitOfWork
from app.modules.analytics.domain.rules.kz_counts import (
    GUEST_SCREEN,
    GUEST_SCREEN_COUNTER,
    ROLLING_AVERAGE_ROWS,
    average_count,
    catch_up_range,
    days_to_count,
    guest_estimate,
    is_alert_due,
    is_month_write_due,
    month_bounds,
    previous_month,
    rounded_count,
)

logger = logging.getLogger(__name__)

# The contract value of `AdminStaffAlertType` (notifications.admin.yaml), not the data-model
# example `kz_users_threshold`; its only param is `user_count` (notifications params whitelist).
THRESHOLD_ALERT_TYPE: Final = "daily_users_threshold"
THRESHOLD_ALERT_ROLES: Final[tuple[StaffRole, ...]] = ("super_admin", "admin")
THRESHOLD_ALERT_PARAM: Final = "user_count"


class CountKzUsersUseCase:
    """`analytics.count_kz_users` (analytics-design.md "Regulator counter"; analytics.md §7;
    BRQ-13 S4 steps 1-2, R9, A13, AC10; BRQ-14 R12; Q-ANALYTICS-4 to 6; D-26).

    `today` is the Asia/Almaty date of the run. The listing session only reads which of the
    `CATCH_UP_DAYS` before yesterday already have a row, and its transaction ends there. Then:

    1. Every day to count (the missing ones oldest first, then yesterday, which is always
       recounted) is written in a session of its own: the auth count of that day and the guest
       estimate from the guest feed `screen_view` counter, upserted by day. A failing day (an
       expired day is a `ValueError` from auth) is rolled back, logged at ERROR and left for the
       next run.
    2. On the 1st, the month that just ended is written: auth's unique users of the month and
       the mean of its daily rows. On the `CATCH_UP_DAYS` after it the month is written again
       when it has no row or this run filled one of its days, so a late day corrects the mean.
       With no daily row, or a month auth no longer holds, nothing is written.
    3. The rolling average of the newest `ROLLING_AVERAGE_ROWS` daily rows is checked under an
       advisory lock. Above 80 000, and with no alert in the last 30 days, an
       `analytics_threshold_alerts` row is written and one staff alert sent on the same session.

    Steps 2 and 3 raise on failure, so the worker retries the run with the same tick; the
    days are upserted again and the alert stays at most one per 30 days.
    """

    def __init__(
        self,
        listing: KzCountRepository,
        listing_unit_of_work: UnitOfWork,
        new_session: Callable[[], AbstractAsyncContextManager[AsyncSession]],
        *,
        counts_for: Callable[[AsyncSession], KzCountRepository],
        readers_for: Callable[[AsyncSession], ActiveUserCountReader],
        unit_of_work_for: Callable[[AsyncSession], UnitOfWork],
        alerts: StaffAlertService,
        clock: Clock = utc_now,
    ) -> None:
        self._listing = listing
        self._listing_unit_of_work = listing_unit_of_work
        self._new_session = new_session
        self._counts_for = counts_for
        self._readers_for = readers_for
        self._unit_of_work_for = unit_of_work_for
        self._alerts = alerts
        self._clock = clock

    async def execute(self, today: date) -> KzCountsRun:
        first, last = catch_up_range(today)
        stored = await self._listing.list_daily_days(first, last)
        month = previous_month(today)
        has_month_row = month is not None and await self._listing.has_monthly(month)
        # The listing transaction ends here: each day is counted on a connection of its own.
        await self._listing_unit_of_work.rollback()
        counted_days: list[date] = []
        failed = 0
        for day in days_to_count(today, stored):
            if await self._count_day(day):
                counted_days.append(day)
            else:
                failed += 1
        counted = len(counted_days)
        month_written = None
        if (
            month is not None
            and is_month_write_due(today, month, counted_days, has_month_row)
            and await self._write_month(month)
        ):
            month_written = month
        alerted = await self._check_threshold()
        outcome = KzCountsRun(
            days_counted=counted, days_failed=failed, month_written=month_written, alerted=alerted
        )
        logger.log(
            logging.WARNING if failed else logging.INFO,
            "analytics_kz_users_counted days_counted=%s days_failed=%s month_written=%s alerted=%s",
            counted,
            failed,
            month_written,
            alerted,
        )
        return outcome

    async def _count_day(self, day: date) -> bool:
        try:
            async with self._new_session() as session:
                unit_of_work = self._unit_of_work_for(session)
                try:
                    counts = self._counts_for(session)
                    active = await self._readers_for(session).count_kz_active_users(day)
                    views = await counts.sum_counter(day, GUEST_SCREEN_COUNTER, GUEST_SCREEN)
                    await counts.upsert_daily(
                        KzDailyCount(
                            day=day,
                            count=active.count,
                            guest_estimate=guest_estimate(views),
                            method_version=active.method_version,
                        ),
                        self._clock(),
                    )
                    await unit_of_work.commit()
                except BaseException:
                    await unit_of_work.rollback()
                    raise
        except Exception as error:
            logger.error(
                "analytics_kz_day_failed day=%s error=%s", day, type(error).__name__, exc_info=True
            )
            return False
        return True

    async def _write_month(self, month: str) -> bool:
        async with self._new_session() as session:
            unit_of_work = self._unit_of_work_for(session)
            try:
                counts = self._counts_for(session)
                first, last = month_bounds(month)
                days = await counts.list_daily(first, last)
                average = average_count([row.count for row in days])
                if average is None:
                    logger.warning(
                        "analytics_kz_month_skipped month=%s reason=no_daily_rows", month
                    )
                    await unit_of_work.rollback()
                    return False
                try:
                    unique_users = await self._readers_for(session).count_kz_active_users_in_month(
                        month
                    )
                except ValueError as error:
                    # The month's first day left auth's 35-day window: the row stays as it is.
                    logger.warning(
                        "analytics_kz_month_not_counted month=%s reason=%s", month, error
                    )
                    await unit_of_work.rollback()
                    return False
                await counts.upsert_monthly(
                    month, unique_users, average, days[-1].method_version, self._clock()
                )
                await unit_of_work.commit()
            except BaseException:
                await unit_of_work.rollback()
                raise
        return True

    async def _check_threshold(self) -> bool:
        async with self._new_session() as session:
            unit_of_work = self._unit_of_work_for(session)
            try:
                counts = self._counts_for(session)
                await counts.lock_alerts()
                average = average_count(await counts.list_latest_daily_counts(ROLLING_AVERAGE_ROWS))
                now = self._clock()
                kind = AlertKind.DAILY_USERS_80000.value
                if average is None or not is_alert_due(
                    average, await counts.get_last_alerted_at(kind), now
                ):
                    await unit_of_work.rollback()
                    return False
                await counts.add_alert(kind, average, now)
                await self._alerts.send(
                    session,
                    THRESHOLD_ALERT_TYPE,
                    THRESHOLD_ALERT_ROLES,
                    None,
                    None,
                    {THRESHOLD_ALERT_PARAM: str(rounded_count(average))},
                )
                await unit_of_work.commit()
            except BaseException:
                await unit_of_work.rollback()
                raise
        logger.warning("analytics_kz_threshold_alerted average=%s", average)
        return True
