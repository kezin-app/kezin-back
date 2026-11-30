import asyncio
import inspect
import pkgutil
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest

from app.common.contracts.chat_messages import ChatMessageReader
from app.common.contracts.invitation_files import InvitationAdminReader
from app.common.contracts.media import MediaAttachmentService, MediaNotFound
from app.common.contracts.moderation_targets import ModerationTargetReader
from app.core import dependencies
from app.modules.reports.infrastructure import integrations

PACKAGE = "app.modules.reports.infrastructure.integrations."
BINDINGS: list[tuple[Callable[[], Any], type, str, str]] = [
    (dependencies.get_event_moderation_target_reader, ModerationTargetReader, "events", "14"),
    (dependencies.get_message_moderation_target_reader, ModerationTargetReader, "chats", "19"),
    (
        dependencies.get_invitation_moderation_target_reader,
        ModerationTargetReader,
        "invitations",
        "16",
    ),
    (dependencies.get_media_attachment_service, MediaAttachmentService, "media", "8"),
    (dependencies.get_invitation_admin_reader, InvitationAdminReader, "invitations", "16"),
    (dependencies.get_chat_message_reader, ChatMessageReader, "chats", "19"),
]
IDS = [getter.__name__ for getter, *_ in BINDINGS]


@pytest.mark.parametrize(("getter", "port", "owner", "epic"), BINDINGS, ids=IDS)
def test_port_resolves_to_an_interim_epic_10_adapter(
    getter: Callable[[], Any], port: type, owner: str, epic: str
) -> None:
    adapter_class = type(getter())
    module_docstring = sys.modules[adapter_class.__module__].__doc__ or ""

    assert adapter_class.__module__.startswith(PACKAGE)
    assert module_docstring.startswith(
        f"INTERIM (epic 10): stands in for {owner} `{port.__name__}`"
    )
    assert f"epic {epic}" in module_docstring.splitlines()[0] + " ".join(
        module_docstring.splitlines()[:2]
    )
    assert (adapter_class.__doc__ or "").startswith("INTERIM (epic 10):")


@pytest.mark.parametrize(("getter", "port", "owner", "epic"), BINDINGS, ids=IDS)
def test_interim_adapter_implements_every_port_method_with_its_signature(
    getter: Callable[[], Any], port: type, owner: str, epic: str
) -> None:
    adapter_class = type(getter())
    methods = {
        name: member for name, member in vars(port).items() if inspect.iscoroutinefunction(member)
    }

    assert methods
    for name, member in methods.items():
        implementation = getattr(adapter_class, name)
        assert inspect.iscoroutinefunction(implementation), name
        assert list(inspect.signature(implementation).parameters) == list(
            inspect.signature(member).parameters
        ), name


def test_every_adapter_module_of_the_integrations_package_is_bound() -> None:
    bound = {type(getter()).__module__ for getter, *_ in BINDINGS}
    present = {PACKAGE + module.name for module in pkgutil.iter_modules(integrations.__path__)}

    assert present == bound


def test_interim_target_readers_serve_their_types_and_find_nothing() -> None:
    readers = [
        dependencies.get_event_moderation_target_reader(),
        dependencies.get_message_moderation_target_reader(),
        dependencies.get_invitation_moderation_target_reader(),
    ]

    assert set().union(*(reader.supported_types for reader in readers)) == {
        "event",
        "photo",
        "message",
        "invitation",
    }


def test_interim_target_readers_return_none() -> None:
    async def scenario() -> None:
        for reader in (
            dependencies.get_event_moderation_target_reader(),
            dependencies.get_message_moderation_target_reader(),
            dependencies.get_invitation_moderation_target_reader(),
        ):
            for target_type in reader.supported_types:
                assert await reader.snapshot(target_type, uuid4(), None) is None

    asyncio.run(scenario())


def test_interim_media_service_refuses_every_id_and_releases_nothing() -> None:
    async def scenario() -> None:
        service = dependencies.get_media_attachment_service()
        media_id = uuid4()

        with pytest.raises(MediaNotFound):
            await service.attach(None, uuid4(), [media_id], "report_evidence", "reports")  # type: ignore[arg-type]
        assert await service.attach(None, uuid4(), [], "report_evidence", "reports") == {}  # type: ignore[arg-type]
        assert await service.release(None, [media_id], "reports") is None  # type: ignore[arg-type]
        assert await service.retain(None, [media_id], datetime.now(UTC), "r9") is None  # type: ignore[arg-type]

    asyncio.run(scenario())


def test_interim_invitation_reader_finds_nothing_and_has_empty_history() -> None:
    async def scenario() -> None:
        reader = dependencies.get_invitation_admin_reader()

        assert await reader.get_invitation(uuid4()) is None
        history = await reader.get_sender_history(uuid4())
        assert (history.sent_total, history.sent_last_30_days, history.reported_last_30_days) == (
            0,
            0,
            0,
        )
        assert history.cooldown_until is None

    asyncio.run(scenario())
