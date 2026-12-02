import asyncio
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.common.events.envelope import DomainEvent, EventEnvelope
from app.modules.blocks.application.mappers.user_event_mapper import (
    parse_user_deleted,
    parse_user_merged,
)
from app.modules.blocks.application.subscribers import (
    move_merged_blocks_subscriber,
    remove_user_blocks_subscriber,
)
from app.modules.blocks.domain.entities import Block

USER, OTHER, THIRD = uuid4(), uuid4(), uuid4()
DELETED_AT = datetime(2026, 12, 1, 9, 30, tzinfo=UTC)


class _Blocks:
    def __init__(self, removed: list[Block]) -> None:
        self.removed = removed
        self.moves: list[tuple[UUID, UUID]] = []

    async def delete_all_of_user(self, user_id: UUID) -> list[Block]:
        return self.removed

    async def move_user_blocks(self, from_user_id: UUID, to_user_id: UUID) -> int:
        self.moves.append((from_user_id, to_user_id))
        return 2


class _Outbox:
    def __init__(self) -> None:
        self.events: list[DomainEvent] = []

    async def emit(self, event: DomainEvent) -> Any:
        self.events.append(event)


def _envelope(
    name: str, aggregate_id: UUID, payload: dict[str, Any], version: int = 1
) -> EventEnvelope:
    return EventEnvelope(
        outbox_id=uuid4(),
        name=name,
        version=version,
        occurred_at=DELETED_AT,
        aggregate_type=name.split(".")[1],
        aggregate_id=aggregate_id,
        aggregate_seq=1,
        payload=payload,
    )


def _deleted(user_id: UUID = USER) -> EventEnvelope:
    return _envelope(
        "users.user.deleted",
        user_id,
        {"user_id": str(user_id), "deleted_at": DELETED_AT.isoformat(), "held_scopes": []},
        version=2,
    )


def test_deleting_a_user_removes_every_block_and_emits_one_event_per_row() -> None:
    rows = [Block(uuid4(), USER, OTHER, DELETED_AT), Block(uuid4(), THIRD, USER, DELETED_AT)]
    blocks, outbox = _Blocks(rows), _Outbox()
    subscriber = remove_user_blocks_subscriber(lambda _: blocks, lambda _: outbox)  # type: ignore[arg-type, return-value]

    asyncio.run(subscriber.handle(_deleted(), None))  # type: ignore[arg-type]

    assert [event.name for event in outbox.events] == ["blocks.block.removed"] * 2
    assert [event.aggregate_id for event in outbox.events] == [row.id for row in rows]
    for event in outbox.events:
        assert event.payload["reason"] == "account_deleted"
        assert event.payload["removed_at"] == DELETED_AT


def test_a_user_without_blocks_emits_nothing() -> None:
    blocks, outbox = _Blocks([]), _Outbox()
    subscriber = remove_user_blocks_subscriber(lambda _: blocks, lambda _: outbox)  # type: ignore[arg-type, return-value]

    asyncio.run(subscriber.handle(_deleted(), None))  # type: ignore[arg-type]

    assert outbox.events == []


def test_a_merge_moves_the_blocks_and_emits_no_event() -> None:
    blocks = _Blocks([])
    subscriber = move_merged_blocks_subscriber(lambda _: blocks)  # type: ignore[arg-type, return-value]
    event = _envelope(
        "users.user.merged",
        USER,
        {
            "user_id": str(USER),
            "merged_into_user_id": str(OTHER),
            "merged_at": DELETED_AT.isoformat(),
        },
    )

    asyncio.run(subscriber.handle(event, None))  # type: ignore[arg-type]

    assert blocks.moves == [(USER, OTHER)]


def test_subscribers_are_named_and_bound_to_the_contract_events() -> None:
    removal = remove_user_blocks_subscriber(lambda _: None, lambda _: None)  # type: ignore[arg-type, return-value]
    merge = move_merged_blocks_subscriber(lambda _: None)  # type: ignore[arg-type, return-value]

    assert (removal.name, removal.event_name, removal.event_version) == (
        "blocks.remove_user_blocks",
        "users.user.deleted",
        2,
    )
    assert (merge.name, merge.event_name, merge.event_version) == (
        "blocks.move_merged_blocks",
        "users.user.merged",
        1,
    )


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"user_id": str(USER)},
        {"user_id": str(USER), "deleted_at": "2026-12-01T09:30:00"},
        {"user_id": str(OTHER), "deleted_at": DELETED_AT.isoformat()},
        {"user_id": USER, "deleted_at": DELETED_AT.isoformat()},
    ],
)
def test_a_malformed_deleted_payload_is_refused(payload: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        parse_user_deleted(payload, aggregate_id=USER)


@pytest.mark.parametrize(
    "payload",
    [{}, {"user_id": str(USER)}, {"user_id": str(OTHER), "merged_into_user_id": str(THIRD)}],
)
def test_a_malformed_merged_payload_is_refused(payload: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        parse_user_merged(payload, aggregate_id=USER)
