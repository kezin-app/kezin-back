"""Events incidents emits that notifications consumes. Owner: incidents. Consumer: notifications.

INTERIM: the incidents epic does not exist yet, so the events notifications subscribes to
(`_events.md`) are declared here as consumed-event placeholders, as `participations_events.py`
does; nothing emits them yet. The owner epic takes the declaration over into its own module and
deletes this file.
"""

from typing import Final

from app.common.events.envelope import EventDefinition

INCIDENT_REGISTERED: Final = "incidents.incident.registered"
INCIDENT_REGISTERED_VERSION: Final = 1

INCIDENTS_EVENTS: Final = (EventDefinition(INCIDENT_REGISTERED, INCIDENT_REGISTERED_VERSION),)
