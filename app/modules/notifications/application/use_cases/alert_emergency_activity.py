import logging
from uuid import UUID, uuid4

from app.common.clock import Clock
from app.common.contracts.accounts import AccountReader
from app.common.contracts.staff_credentials import StaffCredentialReader
from app.common.events.outbox import EventOutbox
from app.modules.notifications.application.operations.create_staff_alert_operation import (
    create_staff_alert,
)
from app.modules.notifications.domain.entities import NewStaffAlert
from app.modules.notifications.domain.enums import StaffAlertType
from app.modules.notifications.domain.interfaces.repositories import StaffAlertRepository
from app.modules.notifications.domain.rules.staff_alerts import (
    AUDIT_ENTRY_OBJECT_TYPE,
    NO_EMAIL_ACCOUNT_STATES,
    SUPER_ADMIN_ROLES,
)

logger = logging.getLogger(__name__)


class AlertEmergencyActivityUseCase:
    """`audits.emergency_action.recorded` -> `emergency_admin_activity` (story 20-12; BRQ-13
    A17, AC13; SPEC N-6): one alert row per `super_admin` who is not an emergency account and
    not disabled, each with its own e-mail. The acting account itself, and an account without
    staff credentials (which cannot be shown to be non-emergency), are left out. Runs in the
    delivery's transaction; the worker commits."""

    def __init__(
        self,
        staff_alerts: StaffAlertRepository,
        outbox: EventOutbox,
        accounts: AccountReader,
        staff_credentials: StaffCredentialReader,
        clock: Clock,
    ) -> None:
        self._staff_alerts = staff_alerts
        self._outbox = outbox
        self._accounts = accounts
        self._staff_credentials = staff_credentials
        self._clock = clock

    async def execute(self, entry_id: UUID, actor_id: UUID | None) -> int:
        """The number of alerts written."""
        candidates = [
            user_id
            for user_id in await self._accounts.list_staff_user_ids(SUPER_ADMIN_ROLES)
            if user_id != actor_id
        ]
        states = await self._staff_credentials.get_staff_accounts(candidates) if candidates else {}
        now = self._clock()
        written = 0
        for user_id in candidates:
            state = states.get(user_id)
            if (
                state is None
                or state.is_emergency
                or state.account_state in NO_EMAIL_ACCOUNT_STATES
            ):
                continue
            alert = NewStaffAlert(
                id=uuid4(),
                alert_type=StaffAlertType.EMERGENCY_ADMIN_ACTIVITY,
                roles=SUPER_ADMIN_ROLES,
                recipient_user_id=user_id,
                object_type=AUDIT_ENTRY_OBJECT_TYPE,
                object_id=entry_id,
                params={},
                created_at=now,
            )
            if await create_staff_alert(
                alert, staff_alerts=self._staff_alerts, outbox=self._outbox
            ):
                written += 1
        logger.info("staff_alert_emergency_activity entry_id=%s recipients=%s", entry_id, written)
        return written
