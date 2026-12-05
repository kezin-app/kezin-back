"""Writes one staff alert and its delivery job requests (story 20-12; BRQ-13 A2, A17; Decision
D-35). The only code that inserts `notification_staff_alerts` rows. Runs on the caller's session
and never commits, so a rollback of the caller leaves no row and no job request."""

from app.common.events.jobs import JobRequest
from app.common.events.outbox import EventOutbox
from app.modules.notifications.domain.entities import NewStaffAlert
from app.modules.notifications.domain.interfaces.repositories import StaffAlertRepository
from app.modules.notifications.domain.rules.staff_alerts import (
    SEND_STAFF_ALERT_EMAIL_JOB_NAME,
    SEND_STAFF_WEB_PUSH_JOB_NAME,
    WEB_PUSH_ALERT_TYPES,
    staff_alert_email_queueing_lock,
    staff_web_push_queueing_lock,
)


async def create_staff_alert(
    alert: NewStaffAlert, *, staff_alerts: StaffAlertRepository, outbox: EventOutbox
) -> bool:
    """Inserts the alert and requests its e-mail (and, for `case_deadline_80`, its web push).
    Returns False when the same alert exists: nothing is written or requested."""
    if not await staff_alerts.insert(alert):
        return False
    args = {"alert_id": str(alert.id)}
    await outbox.request_job(
        JobRequest(
            job_name=SEND_STAFF_ALERT_EMAIL_JOB_NAME,
            args=args,
            queueing_lock=staff_alert_email_queueing_lock(alert.id),
        )
    )
    if alert.alert_type in WEB_PUSH_ALERT_TYPES:
        await outbox.request_job(
            JobRequest(
                job_name=SEND_STAFF_WEB_PUSH_JOB_NAME,
                args=args,
                queueing_lock=staff_web_push_queueing_lock(alert.id),
            )
        )
    return True
