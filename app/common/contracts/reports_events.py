"""Events consumed from reports. Owner: reports. Consumer: users.

Reports does not exist yet, so the five events users subscribes to (`_events.md`) are declared
here as consumed-event placeholders, as `legal_documents.document.took_effect` is (users story
3-10 decision, 2026-11-28); nothing emits them yet. The reports epic takes the declarations over
into its own module.
"""

from typing import Final

from app.common.events.envelope import EventDefinition

MODERATION_ACTION_APPLIED: Final = "reports.moderation_action.applied"
MODERATION_ACTION_APPLIED_VERSION: Final = 3
MODERATION_ACTION_REVERTED: Final = "reports.moderation_action.reverted"
MODERATION_ACTION_REVERTED_VERSION: Final = 2
MODERATION_ACTION_ENDED: Final = "reports.moderation_action.ended"
MODERATION_ACTION_ENDED_VERSION: Final = 2
AGE_CHECK_EXPIRED: Final = "reports.age_check.expired"
AGE_CHECK_EXPIRED_VERSION: Final = 1
AGE_CHECK_CONFIRMED: Final = "reports.age_check.confirmed"
AGE_CHECK_CONFIRMED_VERSION: Final = 1

REPORTS_EVENTS: Final = (
    EventDefinition(MODERATION_ACTION_APPLIED, MODERATION_ACTION_APPLIED_VERSION),
    EventDefinition(MODERATION_ACTION_REVERTED, MODERATION_ACTION_REVERTED_VERSION),
    EventDefinition(MODERATION_ACTION_ENDED, MODERATION_ACTION_ENDED_VERSION),
    EventDefinition(AGE_CHECK_EXPIRED, AGE_CHECK_EXPIRED_VERSION),
    EventDefinition(AGE_CHECK_CONFIRMED, AGE_CHECK_CONFIRMED_VERSION),
)
