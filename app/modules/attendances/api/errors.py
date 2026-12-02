# Every code `attendances.md` §8 and the contract error registry assign to `attendances`, with the
# status of `_errors.md`. Codes of other owners the module raises (EVENT_NOT_FOUND,
# PHONE_VERIFICATION_REQUIRED, RISK_ACKNOWLEDGMENT_REQUIRED, ADMIN_CASE_LINK_INVALID,
# INVALID_SORT_KEY, IDEMPOTENCY_KEY_*) are registered by their owners and reused here.
ERROR_STATUS: dict[str, int] = {
    "ATTENDANCE_NOT_AVAILABLE": 409,
    "QR_CODE_INVALID": 422,
    "QR_CODE_OTHER_EVENT": 409,
    "QR_CODE_NOT_YET_VALID": 409,
    "QR_CODE_EXPIRED": 409,
    "ORGANIZER_CANNOT_SCAN": 409,
    "SCAN_JOIN_EVENT_STARTED": 409,
    "SCAN_JOIN_APPROVAL_ONLY": 409,
    "CHECK_OFF_NOT_OPEN": 409,
    "CHECK_OFF_WINDOW_CLOSED": 409,
    "ATTENDANCE_USER_NOT_PARTICIPANT": 422,
    "ATTENDANCE_AUTHOR_RECORD_LOCKED": 409,
    "ATTENDANCE_QR_REMOVAL_CONFIRMATION_REQUIRED": 409,
    "ATTENDANCE_CORRECTION_REASON_REQUIRED": 422,
    "ATTENDANCE_CORRECTION_WINDOW_OPEN": 409,
    "ATTENDANCE_RECORD_ALREADY_EXISTS": 409,
    "ATTENDANCE_RECORD_NOT_FOUND": 404,
}

# INTERIM (epic 15): these codes are owned by participations (contract error registry), which is
# not built, and attendances raises them for the scanner join. They are registered here under that
# owner so each has a status; the participations epic registers them in its own module and deletes
# this map and its merge in `error_registry.py`.
PARTICIPATIONS_INTERIM_ERROR_STATUS: dict[str, int] = {
    "EVENT_FULL": 409,
    "EVENT_RESTRICTION_NOT_MET": 403,
    "GENDER_NOT_DECLARED": 409,
}
