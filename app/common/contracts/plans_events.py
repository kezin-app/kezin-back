"""Names and versions of the plans events other modules subscribe to (`_events.md`).
Owner: plans. Consumer: notifications.

Plans declares and emits them in `app/modules/plans/domain/events.py` (story 18-6) and registers
them there; a unit test compares the two. The constants live here so a consumer subscribes
without importing the plans module.
"""

from typing import Final

REMINDER_DUE: Final = "plans.reminder.due"
REMINDER_DUE_VERSION: Final = 1
