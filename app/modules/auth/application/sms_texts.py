"""Text of the sign-in code SMS (Q-E2-6; BRQ-14 S1.3)."""

from app.common.localization.service import translate

SIGN_IN_CODE_SMS_KEY = "sms_sign_in_code"


def sign_in_code_sms_text(code: str, *, autofill_domain: str, android_app_hash: str) -> str:
    """The code text in the request language (ru fallback), then each auto-fill line whose
    setting is not empty: the Android SMS Retriever app hash, then the iOS domain-bound line
    `@<domain> #<code>`, which Apple requires as the last line."""
    lines = [translate(SIGN_IN_CODE_SMS_KEY).format(code=code)]
    if android_app_hash:
        lines.append(android_app_hash)
    if autofill_domain:
        lines.append(f"@{autofill_domain} #{code}")
    return "\n".join(lines)
