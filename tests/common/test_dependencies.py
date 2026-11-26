import inspect
import sys
from collections.abc import Callable
from typing import Any

import pytest

from app.common.contracts.attendance_stats import AttendanceStatsReader
from app.common.contracts.automated_decisions import AutomatedDecisionReader
from app.common.contracts.blocks import BlockReader
from app.common.contracts.catalogs import CatalogReader
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.contracts.legal_documents import LegalDocumentVersionReader
from app.common.contracts.media import MediaReader
from app.common.contracts.open_matters import OpenMattersReader
from app.common.contracts.organizer_event_stats import OrganizerEventStatsReader
from app.common.contracts.reliability import ReliabilityReader
from app.common.contracts.text_screening import TextScreeningService
from app.common.contracts.working_days import WorkingDayCalendarReader
from app.core import dependencies

INTERIM_ADAPTER_PACKAGE = "app.modules.users.infrastructure.integrations."
CONSUMED_PORT_BINDINGS: list[tuple[Callable[[], Any], type, str]] = [
    (dependencies.get_catalog_reader, CatalogReader, "catalogs"),
    (dependencies.get_legal_document_version_reader, LegalDocumentVersionReader, "legal_documents"),
    (dependencies.get_text_screening_service, TextScreeningService, "reports"),
    (dependencies.get_open_matters_reader, OpenMattersReader, "reports"),
    (dependencies.get_automated_decision_reader, AutomatedDecisionReader, "reports"),
    (dependencies.get_block_reader, BlockReader, "blocks"),
    (dependencies.get_organizer_event_stats_reader, OrganizerEventStatsReader, "events"),
    (dependencies.get_event_reader, EventReader, "events"),
    (dependencies.get_event_membership_reader, EventMembershipReader, "participations"),
    (dependencies.get_reliability_reader, ReliabilityReader, "participations"),
    (dependencies.get_attendance_stats_reader, AttendanceStatsReader, "attendances"),
    (dependencies.get_media_reader, MediaReader, "media"),
    (dependencies.get_working_day_calendar_reader, WorkingDayCalendarReader, "app_configs"),
]


def _port_methods(port: type) -> dict[str, inspect.Signature]:
    return {
        name: inspect.signature(member)
        for name, member in vars(port).items()
        if inspect.iscoroutinefunction(member)
    }


@pytest.mark.parametrize(
    ("getter", "port", "owner"),
    CONSUMED_PORT_BINDINGS,
    ids=[port.__name__ for _, port, _ in CONSUMED_PORT_BINDINGS],
)
def test_consumed_port_resolves_to_an_interim_epic_3_adapter(
    getter: Callable[[], Any], port: type, owner: str
) -> None:
    adapter = getter()
    adapter_class = type(adapter)
    module_docstring = sys.modules[adapter_class.__module__].__doc__ or ""

    assert adapter_class.__module__.startswith(INTERIM_ADAPTER_PACKAGE)
    assert module_docstring.startswith(f"INTERIM (epic 3): stands in for {owner} `{port.__name__}`")
    assert (adapter_class.__doc__ or "").startswith("INTERIM (epic 3):")


@pytest.mark.parametrize(
    ("getter", "port"),
    [(getter, port) for getter, port, _ in CONSUMED_PORT_BINDINGS],
    ids=[port.__name__ for _, port, _ in CONSUMED_PORT_BINDINGS],
)
def test_interim_adapter_implements_every_port_method_with_its_signature(
    getter: Callable[[], Any], port: type
) -> None:
    adapter_class = type(getter())

    for name, signature in _port_methods(port).items():
        implementation = getattr(adapter_class, name)
        assert inspect.iscoroutinefunction(implementation), name
        assert list(inspect.signature(implementation).parameters) == list(signature.parameters), (
            name
        )


def test_the_catalog_reader_reads_the_backend_seed_directory() -> None:
    assert (dependencies.CATALOG_SEED_DIRECTORY / "city.json").is_file()
    assert (dependencies.CATALOG_SEED_DIRECTORY / "categories.json").is_file()
