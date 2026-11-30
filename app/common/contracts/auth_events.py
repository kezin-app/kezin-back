"""Events auth emits that other modules consume. Owner: auth. Consumers: audits
(`auth.staff.signed_in`, `auth.staff.locked`), notifications (`auth.staff.locked`).

Auth declares and emits the two staff events (admin foundation story 13-3) and registers them in
`AUTH_EVENTS`; the constants live here so a consumer subscribes by name and version without
importing the auth module.
"""

from typing import Final

from app.common.events.envelope import EventDefinition

STAFF_SIGNED_IN: Final = "auth.staff.signed_in"
STAFF_SIGNED_IN_VERSION: Final = 1
STAFF_LOCKED: Final = "auth.staff.locked"
STAFF_LOCKED_VERSION: Final = 1

AUTH_STAFF_EVENTS: Final = (
    EventDefinition(STAFF_SIGNED_IN, STAFF_SIGNED_IN_VERSION),
    EventDefinition(STAFF_LOCKED, STAFF_LOCKED_VERSION),
)
