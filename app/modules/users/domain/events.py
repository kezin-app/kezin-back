"""Events users emits through the platform outbox (`_events.md`); registered in app/core.

`users.user.deleted` v2 is declared so its consumers can subscribe; the users epic emits it
when an account deletion completes (BRQ-02 S5.3).
"""

from typing import Final

from app.common.events.envelope import EventDefinition

USER_DELETED: Final = "users.user.deleted"
USER_DELETED_VERSION: Final = 2

USERS_EVENTS: Final = (EventDefinition(USER_DELETED, USER_DELETED_VERSION),)
