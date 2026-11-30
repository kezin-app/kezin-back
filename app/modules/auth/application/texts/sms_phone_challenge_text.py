"""Text of the SMS that carries a phone challenge code (BRQ-13 A12)."""

from typing import Literal

from app.common.localization.service import reset_locale, set_locale, translate

PHONE_CHALLENGE_SMS_KEY = "sms_phone_challenge_code"


def sms_phone_challenge_text(code: str, *, language: Literal["ru", "kk", "en"]) -> str:
    """The code text in the language of the person who receives it, not the staff member's."""
    token = set_locale(language)
    try:
        return translate(PHONE_CHALLENGE_SMS_KEY).format(code=code)
    finally:
        reset_locale(token)
