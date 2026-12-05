"""Events users emits that other modules consume. Owner: users. Consumers: media and events (and,
in their epics, invitations, chats and requests).

Users declares and emits `users.legal_hold.released` (admin foundation story 13-8) and registers
it in `USERS_EVENTS`; the constants live here so a consumer subscribes by name and version without
importing the users module. `users.user.deleted` v2 is declared in users.
"""

from typing import Final

LEGAL_HOLD_RELEASED: Final = "users.legal_hold.released"
LEGAL_HOLD_RELEASED_VERSION: Final = 1

# Declared and emitted by users; the name and version are here so consumers (media, invitations,
# chats) subscribe without importing the users module.
USER_DELETED: Final = "users.user.deleted"
USER_DELETED_VERSION: Final = 2
USER_MERGED: Final = "users.user.merged"
USER_MERGED_VERSION: Final = 1

# Declared and emitted by users (AD-10, BRQ-02 S5.1); consumer: events (and, in their epics,
# participations and chats).
USER_STATUS_CHANGED: Final = "users.user.status_changed"
USER_STATUS_CHANGED_VERSION: Final = 2
USER_DELETION_REQUESTED: Final = "users.user.deletion_requested"
USER_DELETION_REQUESTED_VERSION: Final = 1

# Declared and emitted by users (data exports, BRQ-02 S6.2-S6.3); consumer: requests.
EXPORT_REQUESTED: Final = "users.export.requested"
EXPORT_REQUESTED_VERSION: Final = 1
EXPORT_READY: Final = "users.export.ready"
EXPORT_READY_VERSION: Final = 1
EXPORT_EXPIRED: Final = "users.export.expired"
EXPORT_EXPIRED_VERSION: Final = 1
