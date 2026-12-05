"""FCM registration tokens (BRQ-10 4.7)."""

import re
from typing import Final

# Contract bounds of `NotificationPushTokenRequest.token`.
MIN_TOKEN_LENGTH: Final = 16
MAX_TOKEN_LENGTH: Final = 4096

# FCM registration tokens are URL-safe: letters, digits and `-`, `_`, `:` (and `.` in older
# formats). Anything else, whitespace included, cannot be a token.
_TOKEN_PATTERN: Final = re.compile(r"[A-Za-z0-9_\-:.]+")


def is_valid_push_token(token: str) -> bool:
    return MIN_TOKEN_LENGTH <= len(token) <= MAX_TOKEN_LENGTH and bool(
        _TOKEN_PATTERN.fullmatch(token)
    )
