"""Events attendances emits that other modules consume. Owner: attendances. Consumers:
participations (reliability samples) and analytics.

Attendances declares and emits them and registers them in `ATTENDANCES_EVENTS`; the names and
versions live here so a consumer subscribes without importing the attendances module.
"""

from typing import Final

EVENT_EVALUATED: Final = "attendances.event.evaluated"
EVENT_EVALUATED_VERSION: Final = 1
RECORDING_CORRECTED: Final = "attendances.recording.corrected"
RECORDING_CORRECTED_VERSION: Final = 1
