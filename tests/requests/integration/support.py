"""Seeds for the requests integration tests: rows are inserted through the ORM model."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from app.modules.requests.infrastructure.persistence.sqlalchemy_models import (
    RequestModel,
    RequestTimelineEntryModel,
)
from tests.integration_helpers import run_db_operation

NOW = datetime.now(UTC)


def seed_request(user_id: UUID, **overrides: Any) -> UUID:
    values: dict[str, Any] = {
        "id": uuid4(),
        "user_id": user_id,
        "type": "join_request",
        "status": "under_review",
        "status_detail": "pending",
        "subject_kind": "event",
        "subject_event_title": "Board games night",
        "source_aggregate_seq": 1,
        "source_updated_at": NOW,
        "created_at": NOW,
        "updated_at": NOW,
    }
    values.update(overrides)
    model = RequestModel(**values)

    async def write(session: Any) -> None:
        session.add(model)
        await session.commit()

    run_db_operation(write)
    return model.id


def seed_timeline(
    request_id: UUID, status_detail: str, occurred_at: datetime, note: str | None
) -> None:
    async def write(session: Any) -> None:
        session.add(
            RequestTimelineEntryModel(
                request_id=request_id,
                status_detail=status_detail,
                note_code=note,
                occurred_at=occurred_at,
                source_outbox_id=uuid4(),
            )
        )
        await session.commit()

    run_db_operation(write)


def days_ago(days: int) -> datetime:
    return NOW - timedelta(days=days)
