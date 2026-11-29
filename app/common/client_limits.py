"""BRQ-confirmed client limits (`AppConfigLimits`, Decision D-29).

One frozen set of constants, changed only by a release. `app_configs_get_config` exposes it and
the request schemas of the modules that enforce a limit use the same numbers. Nothing here is
read from the database, and `minimum_age_years` has no path through `app_parameters` or any
admin operation (founder decision: 18+ only).
"""

from dataclasses import dataclass
from typing import Final


@dataclass(frozen=True)
class ClientLimits:
    otp_code_length: int  # BRQ-01 R7
    otp_code_ttl_seconds: int  # BRQ-01 R7
    otp_resend_seconds: int  # BRQ-01 R7
    pending_action_ttl_seconds: int  # BRQ-01 A5, device-side TTL
    minimum_age_years: int  # BRQ-01 R10
    display_name_min_length: int  # BRQ-01 R11
    display_name_max_length: int  # BRQ-01 R11
    alt_text_max_length: int  # BRQ-02 R12
    image_max_bytes: int  # BRQ-02 R12, BRQ-04 R7
    report_evidence_max_bytes: int  # BRQ-11 4.7
    image_content_types: tuple[str, ...]  # BRQ-02 R12
    event_title_min_length: int  # BRQ-04 4.7
    event_title_max_length: int  # BRQ-04 4.7
    event_description_min_length: int  # BRQ-04 4.7
    event_description_max_length: int  # BRQ-04 4.7
    event_photos_max: int  # BRQ-04 R7
    chat_message_max_length: int  # BRQ-09
    report_description_min_length: int  # BRQ-11 4.7
    report_description_max_length: int  # BRQ-11 4.7
    report_attachments_max: int  # BRQ-11 4.7
    appeal_window_days: int  # BRQ-11 S2.3
    data_export_link_days: int  # BRQ-02 S6.3


CLIENT_LIMITS: Final = ClientLimits(
    otp_code_length=6,
    otp_code_ttl_seconds=300,
    otp_resend_seconds=60,
    pending_action_ttl_seconds=86400,
    minimum_age_years=18,
    display_name_min_length=2,
    display_name_max_length=40,
    alt_text_max_length=120,
    image_max_bytes=10_485_760,
    report_evidence_max_bytes=5_242_880,
    image_content_types=("image/jpeg", "image/png", "image/heic"),
    event_title_min_length=5,
    event_title_max_length=80,
    event_description_min_length=20,
    event_description_max_length=2000,
    event_photos_max=5,
    chat_message_max_length=2000,
    report_description_min_length=20,
    report_description_max_length=1000,
    report_attachments_max=3,
    appeal_window_days=14,
    data_export_link_days=7,
)
