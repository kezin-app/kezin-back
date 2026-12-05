from collections.abc import Collection
from datetime import datetime
from uuid import UUID

from app.common.events.outbox import EventOutbox
from app.modules.participations.domain.events import recalculate_reliability_request
from app.modules.participations.domain.interfaces.repositories import ReliabilityRepository

RECORDED = "recorded"


class RecordReliabilitySamplesUseCase:
    """`attendances.event.evaluated` / `attendances.recording.corrected` → one sample per
    participant going at start with a confirmed confirmation (BRQ-02 S3 step 1;
    Q-PARTICIPATIONS-6), then a recalculation request per sampled user. A not-recorded event
    keeps its samples uncounted (BRQ-02 A3); a correction rewrites them."""

    def __init__(self, reliability: ReliabilityRepository, outbox: EventOutbox) -> None:
        self._reliability = reliability
        self._outbox = outbox

    async def execute(
        self,
        event_id: UUID,
        start_at: datetime,
        recording_status: str,
        participant_user_ids: Collection[UUID],
        now: datetime,
    ) -> int:
        population = await self._reliability.list_sample_population(event_id, start_at)
        attended = set(participant_user_ids)
        await self._reliability.upsert_samples(
            event_id,
            start_at,
            {user_id: user_id in attended for user_id in population},
            counted=recording_status == RECORDED,
            now=now,
        )
        for user_id in population:
            await self._outbox.request_job(recalculate_reliability_request(user_id))
        return len(population)
