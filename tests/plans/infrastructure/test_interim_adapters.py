"""The plans `INTERIM (epic 18)` adapter and its binding (plans-design.md "Interim adapters";
story 18-1, CAP-2). `AttendanceRecordReader` already has the real attendances reader, so plans
binds no interim for it."""

import asyncio
import inspect
import pkgutil
import sys
from uuid import uuid4

from app.common.contracts.chat_unread import ChatUnreadReader
from app.core import dependencies
from app.modules.attendances.public.attendance_record_reader import (
    AttendancesAttendanceRecordReader,
)
from app.modules.plans.infrastructure import integrations
from app.modules.plans.infrastructure.integrations.empty_chat_unread_reader import (
    EmptyChatUnreadReader,
)

PACKAGE = "app.modules.plans.infrastructure.integrations."


def test_chat_unread_reader_resolves_to_the_interim_epic_18_adapter() -> None:
    adapter_class = type(dependencies.get_chat_unread_reader())
    module_docstring = sys.modules[adapter_class.__module__].__doc__ or ""

    assert adapter_class is EmptyChatUnreadReader
    assert adapter_class.__module__.startswith(PACKAGE)
    assert module_docstring.startswith(
        "INTERIM (epic 18): stands in for chats `ChatUnreadReader` until the chats epic (epic 19)"
    )
    assert (adapter_class.__doc__ or "").startswith("INTERIM (epic 18):")


def test_interim_adapter_implements_every_port_method_with_its_signature() -> None:
    methods = {
        name: member
        for name, member in vars(ChatUnreadReader).items()
        if inspect.iscoroutinefunction(member)
    }

    assert set(methods) == {"get_unread"}
    for name, member in methods.items():
        implementation = getattr(EmptyChatUnreadReader, name)
        assert inspect.iscoroutinefunction(implementation), name
        assert list(inspect.signature(implementation).parameters) == list(
            inspect.signature(member).parameters
        ), name


def test_interim_chat_unread_reader_knows_no_chat() -> None:
    reader: ChatUnreadReader = EmptyChatUnreadReader()

    assert asyncio.run(reader.get_unread(uuid4(), [uuid4(), uuid4()])) == {}
    assert asyncio.run(reader.get_unread(uuid4(), [])) == {}


def test_every_adapter_module_of_the_integrations_package_is_bound() -> None:
    present = {PACKAGE + module.name for module in pkgutil.iter_modules(integrations.__path__)}

    assert present == {type(dependencies.get_chat_unread_reader()).__module__}


def test_attendance_record_reader_stays_the_real_attendances_reader() -> None:
    reader = dependencies.get_attendance_record_reader(session=object())  # type: ignore[arg-type]

    assert type(reader) is AttendancesAttendanceRecordReader
    assert not type(reader).__module__.startswith(PACKAGE)
