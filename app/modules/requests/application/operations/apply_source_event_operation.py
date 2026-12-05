from collections.abc import Mapping
from dataclasses import replace
from datetime import datetime
from typing import Any
from uuid import UUID

from app.modules.requests.domain.entities import Request
from app.modules.requests.domain.enums import RequestStatus
from app.modules.requests.domain.interfaces.repositories import RequestProjectionRepository
from app.modules.requests.domain.rules.request_status import may_move, status_for


async def apply_source_event(
    projection: RequestProjectionRepository,
    *,
    template: Request,
    occurred_at: datetime,
    outbox_id: UUID,
    seq: int,
    note_code: str | None = None,
    guard_by_seq: bool = True,
    update_fields: Mapping[str, Any] | None = None,
) -> bool:
    """Applies one source event to the request of `template.id` (requests-design.md §Ordering).

    No row yet (R4): the row is created from the template, whatever event came first. A row moves
    only forward (`may_move`) and, when `guard_by_seq`, only for a higher `aggregate_seq`; an older
    or replayed event adds its timeline entry and changes nothing else. With `guard_by_seq` False
    (waitlist events, whose seq belongs to another aggregate) the state machine is the only guard
    and a refused move adds nothing. `completed_at` is set when the status first leaves
    `under_review` and never cleared. Returns whether the row was created or moved.
    """
    status = status_for(template.type, template.status_detail)
    if status is None:
        raise ValueError(f"{template.status_detail} is not a state of {template.type}")
    row = await projection.get_for_update(template.id)
    if row is None:
        await projection.insert(
            replace(
                template,
                status=status,
                source_aggregate_seq=seq,
                source_updated_at=occurred_at,
                completed_at=None if status is RequestStatus.UNDER_REVIEW else occurred_at,
            )
        )
        await projection.add_timeline_entry(
            template.id,
            status_detail=template.status_detail,
            note_code=note_code,
            occurred_at=occurred_at,
            source_outbox_id=outbox_id,
        )
        return True
    ordered = not guard_by_seq or seq > row.source_aggregate_seq
    moves = ordered and may_move(row.type, row.status_detail, template.status_detail)
    if moves:
        await projection.update(
            row.id,
            status=status,
            status_detail=template.status_detail,
            reason_code=template.reason_code
            if template.reason_code is not None
            else row.reason_code,
            source_aggregate_seq=seq if guard_by_seq else row.source_aggregate_seq,
            source_updated_at=occurred_at,
            updated_at=occurred_at,
            completed_at=(
                occurred_at
                if row.completed_at is None and status is not RequestStatus.UNDER_REVIEW
                else None
            ),
            **(update_fields or {}),
        )
    if moves or guard_by_seq:
        await projection.add_timeline_entry(
            row.id,
            status_detail=template.status_detail,
            note_code=note_code,
            occurred_at=occurred_at,
            source_outbox_id=outbox_id,
        )
    return moves
