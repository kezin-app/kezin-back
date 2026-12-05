"""Events users emits that other modules consume. Owner: users. Consumer: media (and, in their
epics, invitations and chats).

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
