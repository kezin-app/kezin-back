from app.modules.blocks.domain.events import BLOCK_CREATED, BLOCK_REMOVED, BLOCKS_EVENTS


def test_the_module_declares_the_two_contract_events_at_version_one() -> None:
    assert {(event.name, event.version) for event in BLOCKS_EVENTS} == {
        (BLOCK_CREATED, 1),
        (BLOCK_REMOVED, 1),
    }
    assert (BLOCK_CREATED, BLOCK_REMOVED) == ("blocks.block.created", "blocks.block.removed")
