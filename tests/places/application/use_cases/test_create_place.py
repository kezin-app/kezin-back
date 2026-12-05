import asyncio
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.common.admin.audit import AdminAuditContext
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.contracts.catalogs import CatalogItemValue
from app.common.contracts.media import MediaNotFound
from app.common.contracts.staff_credentials import StaffAccountState
from app.modules.places.application import dto
from app.modules.places.application.use_cases import create_place as create_place_module
from app.modules.places.application.use_cases.create_place import CreatePlaceUseCase
from app.modules.places.domain.entities import PlaceDraft
from app.modules.places.domain.exceptions import (
    CatalogItemInvalidError,
    PlaceKindFieldsInvalidError,
    PlacePhotoInvalidError,
)

CITY, DISTRICT, MEDIA = uuid4(), uuid4(), uuid4()
STAFF = StaffPrincipal(uuid4(), uuid4(), StaffRole.MODERATOR, 1)
NOW = datetime(2026, 11, 30, 20, 0, tzinfo=UTC)  # 01:00 on 1 December in Almaty


class _Log:
    def __init__(self) -> None:
        self.steps: list[str] = []


class _AdminPlaces:
    def __init__(self, log: _Log) -> None:
        self.log = log
        self.inserted: tuple[PlaceDraft, date] | None = None

    async def insert_place(
        self, place_id: UUID, draft: PlaceDraft, *, checked_at: date, staff_id: UUID, now: Any
    ) -> None:
        self.log.steps.append("insert")
        self.inserted = (draft, checked_at)


class _Attachments:
    def __init__(self, log: _Log, *, fail: bool = False) -> None:
        self.log = log
        self.fail = fail
        self.attached: Sequence[UUID] = ()

    async def attach(
        self, session: Any, owner_id: UUID, media_ids: Sequence[UUID], *args: Any
    ) -> Any:
        self.log.steps.append("attach")
        if self.fail:
            raise MediaNotFound
        self.attached = media_ids
        return {}


class _Catalogs:
    def __init__(self, *, city_active: bool = True) -> None:
        self.city_active = city_active

    async def get_cities(
        self, ids: Sequence[UUID], language: str
    ) -> Mapping[UUID, CatalogItemValue]:
        return {CITY: CatalogItemValue(CITY, "Алматы", "almaty", self.city_active)}

    async def resolve_district(self, city_id: UUID, lat: float, lng: float) -> UUID | None:
        return DISTRICT


class _AuditService:
    def __init__(self, log: _Log) -> None:
        self.log = log

    async def record_action(self, session: Any, entry: Any) -> UUID:
        self.log.steps.append("audit")
        return uuid4()


class _Credentials:
    async def get_staff_accounts(self, ids: Sequence[UUID]) -> Mapping[UUID, StaffAccountState]:
        return {STAFF.user_id: StaffAccountState("s@example.test", "active", False, None)}


class _UnitOfWork:
    def __init__(self, log: _Log) -> None:
        self.log = log

    async def commit(self) -> None:
        self.log.steps.append("commit")

    async def rollback(self) -> None:
        self.log.steps.append("rollback")


def _command(**overrides: Any) -> dto.UpsertPlaceCommand:
    values: dict[str, Any] = {
        "city_id": CITY,
        "district_id": None,
        "kind": "venue",
        "subtype": "cafe",
        "names": {"ru": "Кофейня", "kk": "Кофейня", "en": "Cafe"},
        "short_description": None,
        "description": {"ru": "Описание", "kk": None, "en": " "},
        "address": "Abay 1",
        "lat": 43.25,
        "lng": 76.92,
        "opening_hours": dto.WeeklyHoursDto(
            days=((dto.TimeIntervalDto("10:00", "22:00"),),) + ((),) * 6
        ),
        "hours_exceptions": (),
        "access": None,
        "how_to_get": None,
        "tips": None,
        "photos": (dto.AdminPhotoInputDto(MEDIA, {"ru": "Фото", "kk": None, "en": None}),),
        "category_ids": (),
        "confirm_checked": False,
    }
    values.update(overrides)
    return dto.UpsertPlaceCommand(**values)


def _use_case(
    log: _Log, attachments: _Attachments, catalogs: _Catalogs, admin_places: _AdminPlaces
) -> CreatePlaceUseCase:
    audit = AdminAuditContext(
        service=_AuditService(log),  # type: ignore[arg-type]
        session_maker=None,  # type: ignore[arg-type]
        credentials=_Credentials(),  # type: ignore[arg-type]
    )
    return CreatePlaceUseCase(
        None,  # type: ignore[arg-type]
        admin_places,  # type: ignore[arg-type]
        catalogs,  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        attachments,  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        audit,
        None,  # type: ignore[arg-type]
        _UnitOfWork(log),  # type: ignore[arg-type]
        clock=lambda: NOW,
    )


@pytest.fixture(autouse=True)
def _no_view(monkeypatch: pytest.MonkeyPatch) -> None:
    async def load(*args: Any, **kwargs: Any) -> str:
        return "view"

    monkeypatch.setattr(create_place_module, "load_admin_place", load)


def test_a_place_is_inserted_with_todays_local_date_photos_claimed_and_the_audit_last() -> None:
    log = _Log()
    admin_places, attachments = _AdminPlaces(log), _Attachments(log)

    asyncio.run(_use_case(log, attachments, _Catalogs(), admin_places).execute(STAFF, _command()))

    assert log.steps == ["insert", "attach", "audit", "commit"]
    assert admin_places.inserted is not None
    draft, checked_at = admin_places.inserted
    assert checked_at == date(2026, 12, 1)
    assert draft.district_id == DISTRICT
    assert draft.description == {"ru": "Описание"}
    assert attachments.attached == [MEDIA]


def test_a_photo_that_cannot_be_claimed_rolls_everything_back_without_an_audit_entry() -> None:
    log = _Log()

    with pytest.raises(PlacePhotoInvalidError):
        asyncio.run(
            _use_case(log, _Attachments(log, fail=True), _Catalogs(), _AdminPlaces(log)).execute(
                STAFF, _command()
            )
        )

    assert log.steps == ["insert", "attach", "rollback"]


def test_kind_fields_are_checked_before_the_catalog_and_nothing_is_written() -> None:
    log = _Log()
    use_case = _use_case(log, _Attachments(log), _Catalogs(city_active=False), _AdminPlaces(log))

    with pytest.raises(PlaceKindFieldsInvalidError):
        asyncio.run(use_case.execute(STAFF, _command(opening_hours=None)))
    with pytest.raises(CatalogItemInvalidError):
        asyncio.run(use_case.execute(STAFF, _command()))

    assert "insert" not in log.steps
