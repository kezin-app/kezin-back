import inspect
import sys
from collections.abc import Callable
from typing import Any, cast

import pytest

from app.common.contracts.attendance_records import AttendanceRecordReader
from app.common.contracts.attendance_stats import AttendanceStatsReader
from app.common.contracts.catalogs import CatalogReader
from app.common.contracts.event_activity import EventActivityReader
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.contracts.organizer_event_stats import OrganizerEventStatsReader
from app.common.contracts.participation_terms import ParticipationTermsService
from app.common.contracts.scanner_join import ScannerJoinService
from app.core import dependencies
from app.modules.catalogs.public.catalog_reader import CatalogsCatalogReader

INTERIM_ADAPTER_PACKAGE = "app.modules.users.infrastructure.integrations."
EVENTS_INTERIM_ADAPTER_PACKAGE = "app.modules.events.infrastructure.integrations."
# Ports events consumes (events story 14-2) that are still interim. `EventMembershipReader` and
# `ParticipationTermsService` are bound to participations (epic 15).
EVENTS_CONSUMED_PORT_BINDINGS: list[tuple[Callable[[], Any], type, str]] = [
    (dependencies.get_attendance_record_reader, AttendanceRecordReader, "attendances"),
]
CONSUMED_PORT_BINDINGS: list[tuple[Callable[[], Any], type, str]] = [
    (dependencies.get_attendance_stats_reader, AttendanceStatsReader, "attendances"),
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


@pytest.mark.parametrize(
    ("getter", "port", "owner"),
    EVENTS_CONSUMED_PORT_BINDINGS,
    ids=[port.__name__ for _, port, _ in EVENTS_CONSUMED_PORT_BINDINGS],
)
def test_events_consumed_port_resolves_to_an_interim_epic_14_adapter(
    getter: Callable[[], Any], port: type, owner: str
) -> None:
    adapter_class = type(getter())
    module_docstring = sys.modules[adapter_class.__module__].__doc__ or ""

    assert adapter_class.__module__.startswith(EVENTS_INTERIM_ADAPTER_PACKAGE)
    assert module_docstring.startswith(
        f"INTERIM (epic 14): stands in for {owner} `{port.__name__}`"
    )
    assert (adapter_class.__doc__ or "").startswith("INTERIM (epic 14):")
    for name, signature in _port_methods(port).items():
        implementation = getattr(adapter_class, name)
        assert inspect.iscoroutinefunction(implementation), name
        assert list(inspect.signature(implementation).parameters) == list(signature.parameters), (
            name
        )


def test_a_port_consumed_by_events_has_one_binding() -> None:
    getters = [
        getter
        for name, getter in vars(dependencies).items()
        if name.startswith("get_") and callable(getter)
    ]
    annotations = [
        getattr(inspect.signature(getter).return_annotation, "__name__", "")
        for getter in getters
        if inspect.isfunction(getter)
    ]

    for _, port, _ in EVENTS_CONSUMED_PORT_BINDINGS:
        assert annotations.count(port.__name__) == 1, port.__name__


def test_the_membership_reader_is_bound_to_participations_with_every_port_method() -> None:
    reader = dependencies.get_event_membership_reader(session=cast(Any, object()))

    assert type(reader).__module__.startswith("app.modules.participations.public.")
    for name, signature in _port_methods(EventMembershipReader).items():
        implementation = getattr(type(reader), name)
        assert inspect.iscoroutinefunction(implementation), name
        assert list(inspect.signature(implementation).parameters) == list(signature.parameters), (
            name
        )


def test_the_terms_service_is_bound_to_participations_with_every_port_method() -> None:
    service = dependencies.get_participation_terms_service()

    assert type(service).__module__.startswith("app.modules.participations.public.")
    for name, signature in _port_methods(ParticipationTermsService).items():
        implementation = getattr(type(service), name)
        assert inspect.iscoroutinefunction(implementation), name
        assert list(inspect.signature(implementation).parameters) == list(signature.parameters), (
            name
        )


def test_the_scanner_join_service_is_bound_to_participations_with_every_port_method() -> None:
    service = dependencies.get_scanner_join_service(session=cast(Any, object()))

    assert type(service).__module__.startswith("app.modules.participations.public.")
    assert not (type(service).__doc__ or "").startswith("INTERIM")
    for name, signature in _port_methods(ScannerJoinService).items():
        implementation = getattr(type(service), name)
        assert inspect.iscoroutinefunction(implementation), name
        assert list(inspect.signature(implementation).parameters) == list(signature.parameters), (
            name
        )


def test_the_catalog_reader_is_the_catalogs_reader_over_the_request_session() -> None:
    reader = dependencies.get_catalog_reader(session=cast(Any, object()))

    assert isinstance(reader, CatalogsCatalogReader)
    assert not type(reader).__module__.startswith(INTERIM_ADAPTER_PACKAGE)
    for name, signature in _port_methods(CatalogReader).items():
        implementation = getattr(type(reader), name)
        assert inspect.iscoroutinefunction(implementation), name
        assert list(inspect.signature(implementation).parameters) == list(signature.parameters)


class _ExportProvider:
    def __init__(self, module: str) -> None:
        self.module = module

    async def export_user_data(self, user_id: Any) -> dict[str, object]:
        return {}


def test_the_events_participations_and_reports_export_providers_are_bound() -> None:
    modules = {"events", "participations", "reports"}
    assert dependencies.EXPECTED_EXPORT_MODULES == frozenset(modules)
    assert sorted(p.module for p in dependencies.get_export_providers()) == sorted(modules)
    assert set(dependencies.build_export_providers()) == modules


def test_export_providers_are_bound_by_their_module() -> None:
    events, chats = _ExportProvider("events"), _ExportProvider("chats")

    bound = dependencies.build_export_providers([events, chats], ["events", "chats"])

    assert dict(bound) == {"events": events, "chats": chats}
    with pytest.raises(TypeError):
        bound["reports"] = events  # type: ignore[index]


def test_an_expected_module_without_a_provider_is_refused() -> None:
    with pytest.raises(
        dependencies.ExportProviderRegistryError,
        match="no personal data export provider is bound for: chats, reports",
    ):
        dependencies.build_export_providers(
            [_ExportProvider("events")], ["reports", "events", "chats"]
        )


def test_a_module_bound_twice_and_a_users_provider_are_refused() -> None:
    with pytest.raises(dependencies.ExportProviderRegistryError, match="more than one"):
        dependencies.build_export_providers([_ExportProvider("events"), _ExportProvider("events")])
    with pytest.raises(dependencies.ExportProviderRegistryError, match="users itself"):
        dependencies.build_export_providers([_ExportProvider("users")])


def test_api_and_worker_refuse_to_start_without_an_expected_export_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.config import get_settings
    from app.main import create_app
    from app.worker import build_runtime

    monkeypatch.setattr(dependencies, "get_export_providers", lambda: ())

    with pytest.raises(dependencies.ExportProviderRegistryError, match="bound for: events"):
        create_app()
    with pytest.raises(dependencies.ExportProviderRegistryError, match="bound for: events"):
        build_runtime(get_settings())


def test_the_worker_jobs_receive_the_bound_export_providers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events = _ExportProvider("events")
    received: list[dict[str, Any]] = []
    real_job = dependencies.build_data_export_job

    def recording_job(**kwargs: Any) -> Any:
        received.append(kwargs)
        return real_job(**kwargs)

    monkeypatch.setattr(dependencies, "get_export_providers", lambda: (events,))
    monkeypatch.setattr(dependencies, "EXPECTED_EXPORT_MODULES", frozenset({"events"}))
    monkeypatch.setattr(dependencies, "build_data_export_job", recording_job)

    jobs = dependencies.build_module_jobs()

    (kwargs,) = received
    assert dict(kwargs["providers"]) == {"events": events}
    assert "users.build_data_export" in {job.name for job in jobs}


def test_a_users_provider_stops_the_worker_jobs_from_being_built(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(dependencies, "get_export_providers", lambda: (_ExportProvider("users"),))

    with pytest.raises(dependencies.ExportProviderRegistryError):
        dependencies.build_module_jobs()


def test_events_provided_ports_resolve_to_the_events_readers() -> None:
    session = cast(Any, object())
    memberships = dependencies.get_event_membership_reader(session=session)
    event_reader = dependencies.get_event_reader(
        session=session,
        memberships=memberships,
        media=cast(Any, object()),
        places=dependencies.get_place_catalog_reader(),
    )
    bound = [
        (event_reader, EventReader),
        (dependencies.get_organizer_event_stats_reader(session=session), OrganizerEventStatsReader),
        (dependencies.get_event_activity_reader(session=session), EventActivityReader),
    ]

    for adapter, port in bound:
        adapter_class = type(adapter)
        assert adapter_class.__module__.startswith("app.modules.events.public."), port
        assert not (adapter_class.__doc__ or "").startswith("INTERIM"), port
        for name, signature in _port_methods(port).items():
            implementation = getattr(adapter_class, name)
            assert inspect.iscoroutinefunction(implementation), name
            assert list(inspect.signature(implementation).parameters) == list(
                signature.parameters
            ), name
