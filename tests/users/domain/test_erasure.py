from datetime import UTC, date, datetime
from uuid import uuid4

from app.common.contracts.open_matters import OpenMatter
from app.modules.users.domain.entities import HeldScope, LegalHold
from app.modules.users.domain.enums import DeletionStatus
from app.modules.users.domain.events import user_deleted_event
from app.modules.users.domain.rules.erasure import (
    DUE_SOON_WORKING_DAYS,
    build_held_scopes,
    erasure_status,
    is_due_soon,
)


def test_nothing_held_gives_no_scope_and_a_completed_request() -> None:
    scopes = build_held_scopes((), ())

    assert scopes == ()
    assert erasure_status(scopes) is DeletionStatus.COMPLETED


def test_a_legal_hold_becomes_a_scope_under_its_own_id() -> None:
    message_ids = (uuid4(), uuid4())
    hold = LegalHold(
        id=uuid4(), held_module="chats", held_object_type="message", held_object_ids=message_ids
    )

    scopes = build_held_scopes([hold], ())

    assert scopes == (
        HeldScope(hold_id=hold.id, module="chats", object_type="message", object_ids=message_ids),
    )
    assert erasure_status(scopes) is DeletionStatus.PARTIALLY_HELD


def test_an_open_matter_becomes_a_scope_under_its_case_id() -> None:
    matter = OpenMatter(case_id=uuid4(), module="media", object_type="media", object_ids=())

    scopes = build_held_scopes((), [matter])

    assert scopes == (
        HeldScope(hold_id=matter.case_id, module="media", object_type="media", object_ids=()),
    )


def test_legal_holds_come_before_open_matters() -> None:
    hold = LegalHold(
        id=uuid4(), held_module="invitations", held_object_type="invitation", held_object_ids=()
    )
    matter = OpenMatter(case_id=uuid4(), module="chats", object_type="message", object_ids=())

    scopes = build_held_scopes([hold], [matter])

    assert [scope.hold_id for scope in scopes] == [hold.id, matter.case_id]


def test_auth_objects_are_never_held() -> None:
    auth_hold = LegalHold(
        id=uuid4(), held_module="auth", held_object_type="session", held_object_ids=(uuid4(),)
    )
    auth_matter = OpenMatter(
        case_id=uuid4(), module="auth", object_type="identity", object_ids=(uuid4(),)
    )
    kept = OpenMatter(case_id=uuid4(), module="chats", object_type="message", object_ids=())

    scopes = build_held_scopes([auth_hold], [auth_matter, kept])

    assert [scope.module for scope in scopes] == ["chats"]
    assert erasure_status(build_held_scopes([auth_hold], [auth_matter])) is DeletionStatus.COMPLETED


def test_a_request_is_due_soon_up_to_the_horizon_and_when_overdue() -> None:
    horizon = date(2026, 12, 2)

    assert DUE_SOON_WORKING_DAYS == 2
    assert is_due_soon(date(2026, 12, 2), horizon)
    assert is_due_soon(date(2026, 11, 20), horizon)
    assert not is_due_soon(date(2026, 12, 3), horizon)


def test_the_deleted_event_carries_the_contract_payload() -> None:
    user_id, hold_id, object_id = uuid4(), uuid4(), uuid4()
    deleted_at = datetime(2026, 11, 27, 9, 0, tzinfo=UTC)

    event = user_deleted_event(
        user_id=user_id,
        deleted_at=deleted_at,
        held_scopes=[
            HeldScope(
                hold_id=hold_id, module="chats", object_type="message", object_ids=(object_id,)
            )
        ],
    )

    assert (event.name, event.version, event.aggregate_id) == ("users.user.deleted", 2, user_id)
    assert event.payload == {
        "user_id": user_id,
        "deleted_at": deleted_at,
        "held_scopes": [
            {
                "hold_id": hold_id,
                "module": "chats",
                "object_type": "message",
                "object_ids": [object_id],
            }
        ],
    }


def test_the_deleted_event_without_holds_has_an_empty_list() -> None:
    event = user_deleted_event(
        user_id=uuid4(), deleted_at=datetime(2026, 11, 27, tzinfo=UTC), held_scopes=()
    )

    assert event.payload["held_scopes"] == []


def test_a_photo_that_is_both_the_target_and_in_the_snapshot_is_held_once() -> None:
    case_id, photo_id, other_id = uuid4(), uuid4(), uuid4()
    target = OpenMatter(
        case_id=case_id, module="media", object_type="media", object_ids=(photo_id,)
    )
    images = OpenMatter(
        case_id=case_id, module="media", object_type="media", object_ids=(photo_id, other_id)
    )

    scopes = build_held_scopes((), [target, images])

    assert scopes == (
        HeldScope(
            hold_id=case_id, module="media", object_type="media", object_ids=(photo_id, other_id)
        ),
    )


def test_merged_scopes_with_one_holding_every_object_hold_every_object() -> None:
    case_id = uuid4()
    one = OpenMatter(case_id=case_id, module="media", object_type="media", object_ids=(uuid4(),))
    every = OpenMatter(case_id=case_id, module="media", object_type="media", object_ids=())

    scopes = build_held_scopes((), [one, every])

    assert [scope.object_ids for scope in scopes] == [()]
