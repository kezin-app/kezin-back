import asyncio
import logging
from uuid import UUID, uuid4

import pytest

from app.modules.notifications.application.use_cases.send_incident_notice import (
    SendIncidentNoticeUseCase,
)
from app.modules.notifications.domain.enums import (
    DeliveryStatus,
    NotificationTargetType,
    NotificationType,
)
from app.modules.notifications.domain.rules.delivery import RETENTION
from tests.notifications.application.use_cases._staff_doubles import (
    NOW,
    Accounts,
    Notifications,
    Outbox,
)

BATCH_JOB = "notifications.deliver_incident_notice_batch"
TEXTS = {"ru": "Произошла утечка", "kk": "Деректер ағып кетті", "en": ""}
NOTICE_ID = uuid4()
INCIDENT_ID = uuid4()


def _use_case(accounts: Accounts) -> tuple[SendIncidentNoticeUseCase, Notifications, Outbox]:
    notifications, outbox = Notifications(), Outbox()
    use_case = SendIncidentNoticeUseCase(
        notifications,  # type: ignore[arg-type]
        accounts,  # type: ignore[arg-type]
        outbox,  # type: ignore[arg-type]
        lambda: NOW,
        new_id=lambda: NOTICE_ID,
    )
    return use_case, notifications, outbox


def test_listed_users_get_items_and_one_batch_without_texts_when_no_sms() -> None:
    kept, also_kept, erased, unknown = (uuid4() for _ in range(4))
    use_case, notifications, outbox = _use_case(
        Accounts(known=[kept, also_kept, erased], erased=[erased])
    )

    count = asyncio.run(
        use_case.execute(
            INCIDENT_ID,
            "listed_users",
            [kept, erased, unknown, kept, also_kept],
            ["in_app", "push"],
            TEXTS,
        )
    )

    assert count == 2
    assert [row.user_id for row in notifications.rows] == [kept, also_kept]
    for row in notifications.rows:
        assert row.type is NotificationType.INCIDENT_NOTICE and row.variant is None
        assert row.params == {
            "incident_texts": {"ru": "Произошла утечка", "kk": "Деректер ағып кетті"}
        }
        assert row.target.type is NotificationTargetType.NONE
        assert row.source_outbox_id == NOTICE_ID
        assert row.delivery_status is DeliveryStatus.PENDING and row.held_until is None
        assert row.counts_in_badge is True
        assert row.expires_at == NOW + RETENTION
    [job] = outbox.jobs
    assert job.job_name == BATCH_JOB
    assert job.queueing_lock == f"{BATCH_JOB}:{NOTICE_ID}:0"
    assert job.args == {
        "notice_id": str(NOTICE_ID),
        "incident_id": str(INCIDENT_ID),
        "user_ids": [str(kept), str(also_kept)],
        "channels": ["in_app", "push"],
    }


def test_sms_only_writes_no_item_and_carries_the_texts_to_the_batch() -> None:
    user_id = uuid4()
    use_case, notifications, outbox = _use_case(Accounts(known=[user_id]))

    assert (
        asyncio.run(use_case.execute(INCIDENT_ID, "listed_users", [user_id], ["sms"], TEXTS)) == 1
    )

    assert notifications.rows == []
    [job] = outbox.jobs
    assert job.args["channels"] == ["sms"]
    assert job.args["texts"] == {"ru": "Произошла утечка", "kk": "Деректер ағып кетті"}


def test_in_app_only_writes_items_that_are_never_pushed() -> None:
    user_id = uuid4()
    use_case, notifications, outbox = _use_case(Accounts(known=[user_id]))

    assert (
        asyncio.run(use_case.execute(INCIDENT_ID, "listed_users", [user_id], ["in_app"], TEXTS))
        == 1
    )

    [row] = notifications.rows
    assert row.delivery_status is DeliveryStatus.NOT_DELIVERED
    assert outbox.jobs == []


def test_all_active_users_are_read_page_by_page_in_batches_of_500() -> None:
    active = [uuid4() for _ in range(1201)]
    accounts = Accounts(active=active)
    use_case, notifications, outbox = _use_case(accounts)

    count = asyncio.run(
        use_case.execute(INCIDENT_ID, "all_active_users", [uuid4()], ["push", "sms"], TEXTS)
    )

    assert count == 1201
    assert accounts.pages == [(0, 500), (500, 500), (1000, 500)]
    assert len(notifications.rows) == 1201
    assert [len(job.args["user_ids"]) for job in outbox.jobs] == [500, 500, 201]
    assert [job.queueing_lock for job in outbox.jobs] == [
        f"{BATCH_JOB}:{NOTICE_ID}:{batch}" for batch in range(3)
    ]


def test_a_full_last_page_reads_one_more_empty_page() -> None:
    accounts = Accounts(active=[uuid4() for _ in range(500)])
    use_case, _, outbox = _use_case(accounts)

    assert (
        asyncio.run(use_case.execute(INCIDENT_ID, "all_active_users", [], ["push"], TEXTS)) == 500
    )
    assert accounts.pages == [(0, 500), (500, 500)]
    assert len(outbox.jobs) == 1


@pytest.mark.parametrize(
    ("user_ids", "channels", "texts"),
    [
        ([], ["in_app"], TEXTS),
        ([uuid4()], [], TEXTS),
        ([uuid4()], ["fax"], TEXTS),
        ([uuid4()], ["in_app"], {"ru": "  "}),
        ([uuid4()], ["in_app"], {"de": "Text"}),
    ],
)
def test_an_empty_audience_or_unusable_input_returns_zero_and_writes_nothing(
    user_ids: list[UUID], channels: list[str], texts: dict[str, str]
) -> None:
    use_case, notifications, outbox = _use_case(Accounts(known=user_ids))

    assert (
        asyncio.run(use_case.execute(INCIDENT_ID, "listed_users", user_ids, channels, texts)) == 0
    )
    assert notifications.rows == [] and outbox.jobs == []


def test_the_notice_text_is_never_logged(caplog: pytest.LogCaptureFixture) -> None:
    user_id = uuid4()
    use_case, _, _ = _use_case(Accounts(known=[user_id]))

    with caplog.at_level(logging.DEBUG):
        asyncio.run(use_case.execute(INCIDENT_ID, "listed_users", [user_id], ["sms"], TEXTS))

    assert "incident_notice_sent" in caplog.text
    assert "утечка" not in caplog.text


def test_an_unknown_audience_never_falls_back_to_every_user() -> None:
    accounts = Accounts(active=[uuid4()])
    use_case, notifications, outbox = _use_case(accounts)

    count = asyncio.run(
        use_case.execute(INCIDENT_ID, "everyone", [], ["push"], TEXTS)  # type: ignore[arg-type]
    )

    assert count == 0
    assert accounts.pages == [] and notifications.rows == [] and outbox.jobs == []


def test_duplicate_listed_ids_get_one_item() -> None:
    user_id = uuid4()
    use_case, notifications, outbox = _use_case(Accounts(known=[user_id]))

    assert (
        asyncio.run(
            use_case.execute(INCIDENT_ID, "listed_users", [user_id, user_id], ["push"], TEXTS)
        )
        == 1
    )
    assert len(notifications.rows) == 1
    assert outbox.jobs[0].args["user_ids"] == [str(user_id)]
