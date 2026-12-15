"""Producer-consumer checks of the staff alert subscribers (story 20-12): the real users
registration (`users.age_review.queued`) and the real staff sign-in lockout (`auth.staff.locked`)
emit the events, and the notifications subscribers turn them into alerts on the real worker."""

import asyncio
from collections.abc import Generator
from datetime import UTC, date, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.dependencies import build_event_registry, build_notification_deps
from app.modules.notifications.application.jobs import build_notification_jobs
from app.modules.notifications.application.subscribers import build_notification_subscribers
from app.modules.notifications.infrastructure.persistence.sqlalchemy_models import (
    NotificationStaffAlertModel,
)
from tests.auth.staff_harness import Staff
from tests.integration_helpers import SEED_CITY_ID
from tests.outbox_harness import OutboxHarness
from tests.sms_sign_in import SmsSignIn, discard_sms, restore_sms

pytestmark = pytest.mark.integration

C1_DOCUMENTS = [
    {"document_type": "terms_of_service", "version": "1.0"},
    {"document_type": "privacy_policy", "version": "1.0"},
    {"document_type": "personal_data_consent", "version": "1.0"},
]


@pytest.fixture()
def client(integration_client: TestClient) -> Generator[TestClient]:
    discard_sms(integration_client.app)
    yield integration_client
    restore_sms(integration_client.app)


def _register(client: TestClient, token: str, date_of_birth: date) -> int:
    response = client.post(
        "/v1/users/registration",
        headers={
            "Accept-Language": "ru",
            "X-App-Version": "2.1.0",
            "X-Client-Instance": "synthetic-notifications-instance",
        },
        json={
            "registration_token": token,
            "consents": {"c1_granted": True, "c5_granted": False, "documents": C1_DOCUMENTS},
            "date_of_birth": date_of_birth.isoformat(),
            "display_name": "Synthetic Person",
            "interest_ids": [],
            "city_id": str(SEED_CITY_ID),
            "device": {"platform": "ios", "device_label": "Synthetic tablet"},
        },
    )
    return response.status_code


def _deliver(settings: Any) -> list[NotificationStaffAlertModel]:
    deps = build_notification_deps(build_event_registry())

    async def run() -> list[NotificationStaffAlertModel]:
        async with OutboxHarness(
            settings,
            events=build_event_registry(),
            subscribers=build_notification_subscribers(deps),
            jobs=build_notification_jobs(deps),
        ) as harness:
            await harness.run_until_idle()
            async with harness.session_maker() as session:
                return list(await session.scalars(select(NotificationStaffAlertModel)))

    return asyncio.run(run())


def test_a_queued_age_review_alerts_the_admins_and_moderators(
    client: TestClient, integration_settings: Any
) -> None:
    sign_in = SmsSignIn(client, integration_settings)
    assert _register(client, sign_in.registration_token(), date(2012, 6, 1)) == 403
    assert _register(client, sign_in.registration_token(), date(1994, 3, 12)) == 403

    [alert] = _deliver(integration_settings)

    assert alert.alert_type == "age_review_queued"
    assert alert.roles == ["super_admin", "admin", "moderator"]
    assert alert.object_type is None and alert.object_id is not None
    assert alert.params == {}


def test_a_staff_lockout_alerts_the_admins_with_the_lock_end(
    client: TestClient, integration_settings: Any
) -> None:
    staff = Staff()
    statuses = [staff.sign_in(client, "synthetic-wrong-password-1").status_code for _ in range(5)]
    assert statuses == [401, 401, 401, 401, 403]
    locked_until = staff.credentials().locked_until
    assert locked_until is not None and locked_until > datetime.now(UTC)

    [alert] = _deliver(integration_settings)

    assert alert.alert_type == "staff_account_locked"
    assert alert.roles == ["super_admin", "admin"]
    assert (alert.object_type, alert.object_id) == ("staff_account", None)
    assert datetime.fromisoformat(str(alert.params["locked_until"])) == locked_until
