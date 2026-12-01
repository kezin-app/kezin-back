# Every code `invitations.md` §8 and the contract error registry assign to `invitations`, with the
# status of `_errors.md`. Codes of other owners the module raises (EVENT_NOT_FOUND,
# EVENT_ALREADY_STARTED, NOT_EVENT_ORGANIZER, DEPENDENCY_UNAVAILABLE, INVALID_SORT_KEY) are reused,
# not registered here.
ERROR_STATUS: dict[str, int] = {
    "PRIVATE_LINK_INVALID": 410,
    "PRIVATE_LINK_NOT_FOUND": 404,
    "PRIVATE_LINK_ALREADY_ACTIVE": 409,
    "PRIVATE_LINK_PUBLIC_EVENT": 409,
    "PRIVATE_LINK_EXPIRY_INVALID": 422,
    "PRIVATE_LINK_MAX_USES_BELOW_USES": 422,
    "EVENT_NOT_INVITABLE": 409,
    "INVITATION_COOLDOWN_ACTIVE": 403,
    "INVITATION_DAILY_LIMIT_REACHED": 429,
    "INVITATION_NOT_FOUND": 404,
    "INVITATION_NOT_ACTIVE": 409,
}

# INTERIM (epic 15): NOT_EVENT_ORGANIZER is owned by participations (contract error registry), which
# is not built. It is registered here under that owner so the code has a status; the participations
# epic registers it in its own module and deletes this map and its entry in `error_registry.py`.
PARTICIPATIONS_INTERIM_ERROR_STATUS: dict[str, int] = {"NOT_EVENT_ORGANIZER": 403}
