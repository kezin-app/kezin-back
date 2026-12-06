import asyncio
from uuid import UUID, uuid4

from app.modules.notifications.application.dto import NotificationDraft
from app.modules.notifications.application.use_cases.notify_new_sign_in import (
    NotifyNewSignInUseCase,
)
from app.modules.notifications.domain.entities import NotificationTarget
from app.modules.notifications.domain.enums import (
    NotificationTargetType,
    NotificationType,
    NotificationVariant,
)
from tests.notifications.application.use_cases._account_doubles import (
    Accounts,
    Pipeline,
    Tokens,
)


def _draft(user_id: UUID, session_id: UUID | None) -> NotificationDraft:
    return NotificationDraft(
        recipient_ids=(user_id,),
        type=NotificationType.ACCOUNT_SECURITY,
        variant=NotificationVariant.NEW_SIGN_IN,
        params={"platform": "android"},
        is_private_event=False,
        target=NotificationTarget(type=NotificationTargetType.SETTINGS),
        source_outbox_id=uuid4(),
        excluded_session_id=session_id,
    )


def _run(pipeline: Pipeline, draft: NotificationDraft | None) -> list[UUID]:
    return asyncio.run(
        NotifyNewSignInUseCase(pipeline.push_tokens(), *pipeline.creation()).execute(draft)
    )


def test_a_sign_in_next_to_another_device_creates_one_n13_for_the_user() -> None:
    user, old_session, new_session = uuid4(), uuid4(), uuid4()
    pipeline = Pipeline(tokens=Tokens({old_session: user, new_session: user}))

    [notification_id] = _run(pipeline, _draft(user, new_session))

    row = pipeline.notifications.rows[notification_id]
    assert (row.user_id, row.type, row.variant) == (
        user,
        NotificationType.ACCOUNT_SECURITY,
        NotificationVariant.NEW_SIGN_IN,
    )
    assert row.params == {"platform": "android"}
    [job] = pipeline.outbox.jobs
    assert job.args["excluded_session_id"] == str(new_session)


def test_a_first_sign_in_or_a_registration_creates_nothing() -> None:
    user, new_session = uuid4(), uuid4()
    only_this_device = Pipeline(tokens=Tokens({new_session: user}))
    another_users_device = Pipeline(tokens=Tokens({uuid4(): uuid4()}))

    assert _run(only_this_device, _draft(user, new_session)) == []
    assert _run(another_users_device, _draft(user, new_session)) == []
    assert only_this_device.outbox.jobs == another_users_device.outbox.jobs == []


def test_a_staff_session_or_an_erased_or_inactive_user_gets_nothing() -> None:
    user, old_session = uuid4(), uuid4()
    tokens = {old_session: user}

    assert _run(Pipeline(tokens=Tokens(tokens)), None) == []
    erased = Pipeline(accounts=Accounts({user: "deleted"}, erased=[user]), tokens=Tokens(tokens))
    assert _run(erased, _draft(user, uuid4())) == []
    suspended = Pipeline(accounts=Accounts({user: "suspended"}), tokens=Tokens(tokens))
    assert _run(suspended, _draft(user, uuid4())) == []
