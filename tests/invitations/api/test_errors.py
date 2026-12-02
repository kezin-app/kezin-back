from app.modules.invitations.api.errors import ERROR_STATUS

# Statuses of `_errors.md` for the 11 codes the contract registry assigns to invitations.
EXPECTED = {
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


def test_invitations_registers_its_eleven_codes() -> None:
    assert ERROR_STATUS == EXPECTED
