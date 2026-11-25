from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from app.common.events.jobs import requested_job_name
from app.common.events.registry import EventRegistry, JobRegistry, SubscriberRegistry


@dataclass(frozen=True)
class OutboxRow:
    outbox_id: UUID
    name: str
    version: int
    aggregate_type: str
    aggregate_id: UUID
    aggregate_seq: int
    payload: Mapping[str, Any]
    schedule_at: datetime | None
    queueing_lock: str | None


@dataclass(frozen=True)
class DeliverEvent:
    """Defer one delivery per subscriber; none when nobody listens."""

    subscribers: tuple[str, ...]


@dataclass(frozen=True)
class DeferJob:
    job_name: str


@dataclass(frozen=True)
class DeadLetter:
    reason: str


DispatchDecision = DeliverEvent | DeferJob | DeadLetter


def decide(
    row: OutboxRow,
    events: EventRegistry,
    subscribers: SubscriberRegistry,
    jobs: JobRegistry,
) -> DispatchDecision:
    job_name = requested_job_name(row.name)
    if job_name is not None:
        if jobs.get(job_name) is None:
            return DeadLetter(f"job {job_name} is not registered")
        return DeferJob(job_name)
    if not events.has(row.name, row.version):
        return DeadLetter(f"event {row.name} v{row.version} is not registered")
    return DeliverEvent(
        tuple(subscriber.name for subscriber in subscribers.for_event(row.name, row.version))
    )
