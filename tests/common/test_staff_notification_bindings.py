"""The composition root binds the two ports notifications provides to its own services (story
20-12); no adapter standing in for notifications is left."""

from pathlib import Path

from app.core import dependencies
from app.modules.notifications.public.incident_notice_service import (
    NotificationsIncidentNoticeService,
)
from app.modules.notifications.public.staff_alert_service import NotificationsStaffAlertService

APP = Path(dependencies.__file__).resolve().parents[1]


def test_staff_alert_and_incident_notice_ports_are_the_notifications_services() -> None:
    assert isinstance(dependencies.get_staff_alert_service(), NotificationsStaffAlertService)
    assert isinstance(
        dependencies.get_incident_notice_service(), NotificationsIncidentNoticeService
    )


def test_no_interim_adapter_stands_in_for_notifications() -> None:
    offenders = [
        str(path.relative_to(APP))
        for path in APP.rglob("*.py")
        if "stands in for notifications" in path.read_text(encoding="utf-8")
    ]
    assert offenders == []
