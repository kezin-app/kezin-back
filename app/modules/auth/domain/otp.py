"""SMS code rules (BRQ-01 R7, R8, A7, A11; auth.md §2.5).

A code has 6 digits, lives 5 minutes and allows 3 attempts. A resend is allowed 60 seconds after
the last code to the number. Per number at most 5 codes per rolling hour, per device
(`X-Client-Instance`) at most 10 code requests per rolling hour (sign-in and phone verification
together, Q-AUTH-2); the request over a limit blocks the number or the device for 1 hour.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from uuid import UUID

OTP_CODE_LENGTH = 6
OTP_TTL = timedelta(minutes=5)
OTP_ATTEMPTS = 3
OTP_RESEND_INTERVAL = timedelta(seconds=60)
OTP_LIMIT_WINDOW = timedelta(hours=1)
OTP_NUMBER_LIMIT = 5
OTP_DEVICE_LIMIT = 10
OTP_BLOCK = timedelta(hours=1)

# The contract pattern of `AuthSmsCodeRequest.phone`: any E.164 number (Q-AUTH-4).
E164_PATTERN = r"^\+[1-9]\d{7,14}$"
# ASCII only: `\d` would also accept other scripts' digits.
_E164 = re.compile(E164_PATTERN, re.ASCII)
_VISIBLE_PHONE_DIGITS = 4


class OtpPurpose(StrEnum):
    SIGN_IN = "sign_in"
    VERIFY_PHONE = "verify_phone"


def is_e164_phone(value: str) -> bool:
    """True when `value` is exactly an E.164 number (`+77011234567`); nothing is normalized."""
    return _E164.fullmatch(value) is not None


def phone_tail(phone: str) -> str:
    """The only form of a phone number allowed in logs: its last 4 digits (`…4567`)."""
    digits = "".join(character for character in phone if character.isdigit())
    return f"…{digits[-_VISIBLE_PHONE_DIGITS:]}"


@dataclass(frozen=True, slots=True)
class OtpLimitState:
    """What Redis holds for one number and one device at the time of a code request.

    Times older than the rolling window may be present; the rules ignore them.
    """

    device_blocked_until: datetime | None
    number_blocked_until: datetime | None
    last_sent_at: datetime | None
    number_sent_at: Sequence[datetime]
    device_requested_at: Sequence[datetime]


class OtpRefusal(StrEnum):
    RESEND_TOO_EARLY = "OTP_RESEND_TOO_EARLY"
    NUMBER_LIMIT_REACHED = "OTP_NUMBER_LIMIT_REACHED"
    DEVICE_LIMIT_REACHED = "OTP_DEVICE_LIMIT_REACHED"


@dataclass(frozen=True, slots=True)
class OtpLimitDecision:
    """`refusal` None: the request is accepted and recorded at `now`.

    Otherwise nothing is recorded, the client may retry at `retry_at`, and the store writes the
    new block `block_number_until` / `block_device_until` when one is set.
    """

    refusal: OtpRefusal | None
    retry_at: datetime | None = None
    block_number_until: datetime | None = None
    block_device_until: datetime | None = None

    @property
    def accepted(self) -> bool:
        return self.refusal is None


def _within_window(times: Sequence[datetime], now: datetime) -> int:
    window_start = now - OTP_LIMIT_WINDOW
    return sum(1 for moment in times if window_start < moment <= now)


def decide_code_request(state: OtpLimitState, now: datetime) -> OtpLimitDecision:
    """Apply the limits in the order of the story: device block, number block, resend interval,
    number count, device count. Each refusal carries the exact retry time (A11)."""
    if state.device_blocked_until is not None and now < state.device_blocked_until:
        return OtpLimitDecision(OtpRefusal.DEVICE_LIMIT_REACHED, state.device_blocked_until)
    if state.number_blocked_until is not None and now < state.number_blocked_until:
        return OtpLimitDecision(OtpRefusal.NUMBER_LIMIT_REACHED, state.number_blocked_until)
    if state.last_sent_at is not None:
        resend_at = state.last_sent_at + OTP_RESEND_INTERVAL
        if now < resend_at:
            return OtpLimitDecision(OtpRefusal.RESEND_TOO_EARLY, resend_at)
    if _within_window(state.number_sent_at, now) >= OTP_NUMBER_LIMIT:
        blocked_until = now + OTP_BLOCK
        return OtpLimitDecision(
            OtpRefusal.NUMBER_LIMIT_REACHED, blocked_until, block_number_until=blocked_until
        )
    if _within_window(state.device_requested_at, now) >= OTP_DEVICE_LIMIT:
        blocked_until = now + OTP_BLOCK
        return OtpLimitDecision(
            OtpRefusal.DEVICE_LIMIT_REACHED, blocked_until, block_device_until=blocked_until
        )
    return OtpLimitDecision(None)


@dataclass(frozen=True, slots=True)
class OtpRecord:
    """`auth:otp:{otp_request_id}` (auth.md §2.5); kept for `OTP_TTL` from `sent_at`."""

    otp_request_id: UUID
    purpose: OtpPurpose
    phone: str
    user_id: UUID | None
    code_hash: str
    attempts_left: int
    sent_at: datetime

    @property
    def expires_at(self) -> datetime:
        return self.sent_at + OTP_TTL
