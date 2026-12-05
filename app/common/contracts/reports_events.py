"""Events consumed from reports. Owner: reports. Consumers: users, media.

The names and versions of the five reports events users subscribes to (`_events.md`). Reports
declares and emits them in `app/modules/reports/domain/events.py` (with the other reports
events); a unit test compares the two. The constants stay here because users and other
consumers import them.
"""

from typing import Final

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
# Consumed by media (epic 8, story 8); reports declares and emits them.
MODERATION_ACTION_FINALIZED: Final = "reports.moderation_action.finalized"
MODERATION_ACTION_FINALIZED_VERSION: Final = 1
CASE_PURGED: Final = "reports.case.purged"
CASE_PURGED_VERSION: Final = 1
# Consumed by invitations (epic 16, stories 9 and 10); reports declares and emits them.
AUTOMATED_DECISION_APPLIED: Final = "reports.automated_decision.applied"
AUTOMATED_DECISION_APPLIED_VERSION: Final = 1
AUTOMATED_DECISION_LIFTED: Final = "reports.automated_decision.lifted"
AUTOMATED_DECISION_LIFTED_VERSION: Final = 2
CASE_CREATED: Final = "reports.case.created"
CASE_CREATED_VERSION: Final = 1
# Consumed by requests (epic 21, story 6); reports declares and emits it.
CASE_STATUS_CHANGED: Final = "reports.case.status_changed"
CASE_STATUS_CHANGED_VERSION: Final = 1
