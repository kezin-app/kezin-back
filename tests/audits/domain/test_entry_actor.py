from uuid import uuid4

import pytest

from app.common.contracts.audit import AuditActor
from app.modules.audits.domain.rules.entry_actor import assert_action_actor, require_access_actor

STAFF = AuditActor("staff", uuid4(), "admin", uuid4(), False)
SYSTEM = AuditActor("system", None, None, None, False)


def test_staff_and_system_actors_are_valid_for_an_action() -> None:
    assert_action_actor(STAFF)
    assert_action_actor(SYSTEM)


@pytest.mark.parametrize(
    "actor",
    [
        AuditActor("staff", None, "admin", None, False),
        AuditActor("staff", uuid4(), None, None, False),
        AuditActor("system", uuid4(), None, None, False),
        AuditActor("system", None, "admin", None, False),
        AuditActor("system", None, None, None, True),
    ],
)
def test_a_malformed_actor_is_refused_for_an_action(actor: AuditActor) -> None:
    with pytest.raises(ValueError):
        assert_action_actor(actor)


def test_an_access_entry_returns_the_staff_id_and_role() -> None:
    assert require_access_actor(STAFF) == (STAFF.actor_id, "admin")


@pytest.mark.parametrize("actor", [SYSTEM, AuditActor("staff", uuid4(), None, None, False)])
def test_an_access_entry_without_a_staff_actor_is_refused(actor: AuditActor) -> None:
    with pytest.raises(ValueError):
        require_access_actor(actor)
