"""Events plans emits that notifications consumes. Owner: plans. Consumer: notifications.

INTERIM: the plans epic does not exist yet, so the events notifications subscribes to
(`_events.md`) are declared here as consumed-event placeholders, as `participations_events.py`
does; nothing emits them yet. The owner epic takes the declaration over into its own module and
deletes this file.
"""

from typing import Final

from app.common.events.envelope import EventDefinition

REMINDER_DUE: Final = "plans.reminder.due"
REMINDER_DUE_VERSION: Final = 1

PLANS_EVENTS: Final = (EventDefinition(REMINDER_DUE, REMINDER_DUE_VERSION),)
