"""Names and versions of the incidents events other modules subscribe to (`_events.md`).
Owner: incidents. Consumer: notifications (staff alert `incident_registered`).

Incidents declares and emits them in `app/modules/incidents/domain/events.py` (story 23-2) and
registers them there; a unit test compares the two. The constants live here so a consumer
subscribes without importing the incidents module.
"""

from typing import Final

INCIDENT_REGISTERED: Final = "incidents.incident.registered"
INCIDENT_REGISTERED_VERSION: Final = 1
