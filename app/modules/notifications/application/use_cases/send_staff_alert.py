import logging
from collections.abc import Collection, Mapping
from uuid import UUID, uuid4

from app.common.clock import Clock
from app.common.events.outbox import EventOutbox
from app.modules.notifications.application.operations.create_staff_alert_operation import (
    create_staff_alert,
)
from app.modules.notifications.domain.entities import NewStaffAlert
from app.modules.notifications.domain.interfaces.repositories import StaffAlertRepository
from app.modules.notifications.domain.rules.staff_alerts import (
    alert_roles,
    clean_alert_params,
    parse_alert_type,
)

logger = logging.getLogger(__name__)


class SendStaffAlertUseCase:
    """`StaffAlertService.send` and the role-addressed alerts of the module's own subscribers
    (story 20-12; BRQ-13 A2, A13, A14, A17; `_ports.md` §StaffAlertService).

    Runs on the caller's session and never commits. Raises nothing: an alert type outside the
    closed set or a role that is not a staff role writes nothing and is logged at ERROR; a param
    outside the whitelist is left out and logged at WARNING (key names only, never values)."""

    def __init__(
        self, staff_alerts: StaffAlertRepository, outbox: EventOutbox, clock: Clock
    ) -> None:
        self._staff_alerts = staff_alerts
        self._outbox = outbox
        self._clock = clock

    async def execute(
        self,
        alert_type: str,
        roles: Collection[str],
        object_type: str | None,
        object_id: UUID | None,
        params: Mapping[str, str],
    ) -> UUID | None:
        """The new alert id, or None when nothing was written (invalid or already stored)."""
        known_type = parse_alert_type(alert_type)
        targeted = alert_roles(roles)
        if known_type is None or not targeted:
            logger.error(
                "staff_alert_rejected alert_type=%s roles=%s object_type=%s object_id=%s",
                alert_type,
                ",".join(sorted(roles)),
                object_type,
                object_id,
            )
            return None
        cleaned, dropped = clean_alert_params(known_type, params)
        if dropped:
            logger.warning(
                "staff_alert_params_dropped alert_type=%s keys=%s", known_type, ",".join(dropped)
            )
        alert = NewStaffAlert(
            id=uuid4(),
            alert_type=known_type,
            roles=targeted,
            recipient_user_id=None,
            object_type=object_type,
            object_id=object_id,
            params=cleaned,
            created_at=self._clock(),
        )
        if not await create_staff_alert(
            alert, staff_alerts=self._staff_alerts, outbox=self._outbox
        ):
            logger.info(
                "staff_alert_exists alert_type=%s object_type=%s object_id=%s",
                known_type,
                object_type,
                object_id,
            )
            return None
        logger.info(
            "staff_alert_created alert_id=%s alert_type=%s object_type=%s object_id=%s",
            alert.id,
            known_type,
            object_type,
            object_id,
        )
        return alert.id
