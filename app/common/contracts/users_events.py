"""Events consumed from users that users does not emit yet. Owner: users. Consumer: media.

`users.legal_hold.released` has no producer until the users admin stories of the admin-foundation
epic (13), so it is declared here as a consumed-event placeholder, as the reports events are in
`reports_events.py`; nothing emits it yet. Epic 13 takes the declaration over into users and adds
the producer-consumer test against media's subscriber. `users.user.deleted` v2 is emitted by
users and declared in its module.
"""

from typing import Final

from app.common.events.envelope import EventDefinition

LEGAL_HOLD_RELEASED: Final = "users.legal_hold.released"
LEGAL_HOLD_RELEASED_VERSION: Final = 1

USERS_PLACEHOLDER_EVENTS: Final = (
    EventDefinition(LEGAL_HOLD_RELEASED, LEGAL_HOLD_RELEASED_VERSION),
)
