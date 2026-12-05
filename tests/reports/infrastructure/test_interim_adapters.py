import pkgutil
import sys
from importlib import import_module

from app.core import dependencies
from app.modules.chats.public.chat_message_reader import ChatsChatMessageReader
from app.modules.chats.public.message_moderation_target_reader import (
    ChatsMessageModerationTargetReader,
)
from app.modules.reports.infrastructure import integrations

PACKAGE = "app.modules.reports.infrastructure.integrations."


def test_no_interim_epic_10_adapter_is_left() -> None:
    modules = [module.name for module in pkgutil.iter_modules(integrations.__path__)]

    assert modules == ["memory_stop_word_cache"]
    for name in modules:
        import_module(PACKAGE + name)
        assert not (sys.modules[PACKAGE + name].__doc__ or "").startswith("INTERIM")


def test_the_chats_ports_are_bound_to_the_chats_readers() -> None:
    from sqlalchemy.ext.asyncio import AsyncSession

    session = AsyncSession()

    assert isinstance(
        dependencies.get_message_moderation_target_reader(session),
        ChatsMessageModerationTargetReader,
    )
    assert isinstance(dependencies.get_chat_message_reader(session), ChatsChatMessageReader)
