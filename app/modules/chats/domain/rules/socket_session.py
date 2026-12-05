"""Who may hold a chat socket and when it closes (chats.yaml `chats_connect_socket`; chats.md §2
"Realtime presence"; BRQ-09 S1, A7, AC12; AD-13; Decision D-19)."""

from datetime import datetime, timedelta
from typing import Final

CLOSE_UNAUTHORIZED: Final = 4401
CLOSE_FORBIDDEN: Final = 4403
CLOSE_TOO_MANY_SOCKETS: Final = 4429
CLOSE_IDLE: Final = 1000
CLOSE_SERVER_ERROR: Final = 1011
CLOSE_TRY_AGAIN_LATER: Final = 1013
ACTIVE_STATUS: Final = "active"

# The token validation answers these codes; the socket closes instead of answering a status
# (Decision D-CHT-40).
_UNAUTHORIZED_CODES: Final = frozenset(
    {
        "INVALID_TOKEN",
        "TOKEN_EXPIRED",
        "SESSION_REVOKED",
        "SESSION_EXPIRED",
        "SESSION_IDLE_EXPIRED",
    }
)
_FORBIDDEN_CODES: Final = frozenset(
    {"FORBIDDEN", "ACCOUNT_SUSPENDED", "ACCOUNT_BANNED", "ACCOUNT_DELETION_PENDING"}
)


def close_code_for_token_error(code: str) -> int | None:
    """The close code of a refused token, None for any other failure (Redis or PostgreSQL down),
    which is a server error and not the client's to fix."""
    if code in _UNAUTHORIZED_CODES:
        return CLOSE_UNAUTHORIZED
    if code in _FORBIDDEN_CODES:
        return CLOSE_FORBIDDEN
    return None


def refusal_of_claims(*, kind: str, scope: str, status: str) -> int | None:
    """4403 for a staff token, a restricted session or an account that is not active; None when
    the session may hold a chat socket (Q-CHATS-1; rubric F20)."""
    if kind != "app" or scope != "full" or status != "active":
        return CLOSE_FORBIDDEN
    return None


def socket_live_until(now: datetime, idle_close: timedelta) -> datetime:
    """Until when a socket counts as live in the registry and the presence: a socket that sends
    no frame for `idle_close` is closed by the server, so its entries lapse with it."""
    return now + idle_close


def closes_on_status_change(previous_status: str, status: str) -> bool:
    """An account that leaves `active` loses its sockets with 4403 (chats.md §6.2; rubric F20);
    any other transition (a lift back to `active`, a ban of a suspended account) closes
    nothing, because those sockets were already refused (Decision D-CHT-58)."""
    return previous_status == ACTIVE_STATUS and status != ACTIVE_STATUS
