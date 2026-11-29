import asyncio
import logging
from uuid import uuid4

import pytest

from app.modules.users.infrastructure.integrations.logging_staff_alert_sender import (
    LoggingStaffAlertSender,
)


def test_the_alert_is_logged_at_warning_and_dropped(caplog: pytest.LogCaptureFixture) -> None:
    object_id = uuid4()

    with caplog.at_level(logging.WARNING):
        result = asyncio.run(
            LoggingStaffAlertSender().send(
                None,  # type: ignore[arg-type]
                "deletion_due_soon",
                {"super_admin", "admin"},
                "deletion",
                object_id,
                {"name": "Private Person"},
            )
        )

    assert result is None
    assert [record.levelno for record in caplog.records] == [logging.WARNING]
    assert "alert_type=deletion_due_soon" in caplog.text
    assert "roles=admin,super_admin" in caplog.text
    assert f"object_id={object_id}" in caplog.text
    assert "Private Person" not in caplog.text
