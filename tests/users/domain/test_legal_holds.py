from uuid import uuid4

from app.modules.users.domain.entities import HeldScope
from app.modules.users.domain.rules.legal_holds import (
    SCOPE_MAX_LENGTH,
    hold_target,
    release_queueing_lock,
    split_held_scopes,
)


def test_a_hold_with_a_case_keeps_the_evidence_of_that_case() -> None:
    case_id = uuid4()

    target = hold_target("Authority request 17", case_id)

    assert (target.held_module, target.held_object_type, target.held_object_ids) == (
        "reports",
        "case",
        (case_id,),
    )
    assert target.scope == f"case:{case_id} evidence"


def test_a_hold_without_a_case_names_the_account_and_cuts_the_reason_for_the_scope() -> None:
    reason = "x" * 300

    target = hold_target(reason, None)

    assert (target.held_module, target.held_object_type, target.held_object_ids) == (
        "users",
        "account",
        (),
    )
    assert target.scope == "x" * SCOPE_MAX_LENGTH


def test_a_scope_remains_while_its_hold_or_case_is_still_held() -> None:
    kept, ended = uuid4(), uuid4()
    stored = (
        HeldScope(kept, "chats", "message", ()),
        HeldScope(ended, "reports", "case", (uuid4(),)),
    )

    remaining, released = split_held_scopes(stored, {kept, uuid4()})

    assert remaining == (stored[0],)
    assert released == (stored[1],)


def test_the_queueing_lock_names_the_job_and_the_hold() -> None:
    hold_id = uuid4()

    assert release_queueing_lock(hold_id) == f"users.release_held_scopes:{hold_id}"
