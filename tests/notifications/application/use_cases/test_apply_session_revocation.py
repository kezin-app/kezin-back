import asyncio
from uuid import UUID, uuid4

from app.modules.notifications.application.dto import NotificationDraft
from app.modules.notifications.application.use_cases.apply_session_revocation import (
    ApplySessionRevocationUseCase,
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


def _notice(user_id: UUID) -> NotificationDraft:
    return NotificationDraft(
        recipient_ids=(user_id,),
        type=NotificationType.ACCOUNT_SECURITY,
        variant=NotificationVariant.SIGNED_OUT_ELSEWHERE,
        params={},
        is_private_event=False,
        target=NotificationTarget(type=NotificationTargetType.SETTINGS),
        source_outbox_id=uuid4(),
    )


def _run(pipeline: Pipeline, session_id: UUID, notice: NotificationDraft | None) -> bool:
    return asyncio.run(
        ApplySessionRevocationUseCase(pipeline.push_tokens(), *pipeline.creation()).execute(
            session_id, notice
        )
    )


def test_any_revocation_deletes_the_token_of_that_session_only() -> None:
    user, revoked, kept = uuid4(), uuid4(), uuid4()
    pipeline = Pipeline(tokens=Tokens({revoked: user, kept: user}))

    assert _run(pipeline, revoked, None) is True

    assert pipeline.tokens.sessions == {kept: user}
    assert pipeline.notifications.rows == {}
    assert _run(pipeline, revoked, None) is False


def test_a_revocation_by_the_user_also_creates_n13_signed_out_elsewhere() -> None:
    user, revoked, kept = uuid4(), uuid4(), uuid4()
    pipeline = Pipeline(tokens=Tokens({revoked: user, kept: user}))

    assert _run(pipeline, revoked, _notice(user)) is True

    [row] = pipeline.notifications.rows.values()
    assert row.variant is NotificationVariant.SIGNED_OUT_ELSEWHERE
    assert pipeline.tokens.sessions == {kept: user}
    assert len(pipeline.outbox.jobs) == 1


def test_an_erased_user_gets_no_notice_but_the_token_still_goes() -> None:
    user, revoked = uuid4(), uuid4()
    pipeline = Pipeline(
        accounts=Accounts({user: "deleted"}, erased=[user]), tokens=Tokens({revoked: user})
    )

    assert _run(pipeline, revoked, _notice(user)) is True

    assert pipeline.notifications.rows == {}
    assert pipeline.tokens.sessions == {}
