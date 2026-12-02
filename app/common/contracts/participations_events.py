"""Events consumed from participations. Owner: participations. Consumer: events.

Participations does not exist yet, so the one event events subscribes to (`_events.md`) is
declared here as a consumed-event placeholder, as `reports_events.py` does for reports; nothing
emits it yet. The participations epic takes the declaration over into its own module.
"""

from typing import Final

from app.common.events.envelope import EventDefinition

PARTICIPATION_ENDED: Final = "participations.participation.ended"
PARTICIPATION_ENDED_VERSION: Final = 1

PARTICIPATIONS_EVENTS: Final = (EventDefinition(PARTICIPATION_ENDED, PARTICIPATION_ENDED_VERSION),)
