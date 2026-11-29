"""The own and public profile, the profile edit and the Commercial badge against the stack, and
the users `PersonReader` over the same rows (users story 3-5 I/O matrix; BRQ-02 S1-S3, S4.1, S7,
A1, A2, A13, R1, R3, R9-R11, R15, AC1-AC3, AC11, AC13).

The consumed ports are the interim adapters, except `CatalogReader`, which is the real catalogs
reader over the migrated tables, and where a test overrides one with a fake through
`app.dependency_overrides`.
"""

from collections.abc import Generator
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.common.contracts.organizer_event_stats import OrganizerEventStats
from app.common.exceptions.base import DependencyUnavailableError
from app.core.dependencies import (
    get_block_reader,
    get_organizer_event_stats_reader,
)
from app.core.outbox.models import OutboxEventModel
from app.modules.catalogs.infrastructure.persistence.sqlalchemy_models import CategoryModel
from app.modules.users.infrastructure.integrations.empty_media_reader import EmptyMediaReader
from app.modules.users.infrastructure.persistence.sqlalchemy_models import UserModel
from app.modules.users.infrastructure.persistence.sqlalchemy_people_repository import (
    SqlAlchemyPeopleRepository,
)
from app.modules.users.public.person_reader import UsersPersonReader
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.integration_helpers import (
    SEED_CITY_ID,
    AuthenticatedUser,
    auth_headers,
    create_authenticated_user,
    run_db_operation,
)

pytestmark = pytest.mark.integration

PRIVATE_KEYS = {
    "phone",
    "phone_verified",
    "date_of_birth",
    "age",
    "email",
    "gender",
    "reliability",
    "commercial",
}


@pytest.fixture()
def client(integration_client: TestClient) -> Generator[TestClient]:
    application: Any = integration_client.app
    yield integration_client
    for dependency in (get_block_reader, get_organizer_event_stats_reader):
        application.dependency_overrides.pop(dependency, None)


def _viewer(client: TestClient, settings: Any) -> AuthenticatedUser:
    return create_authenticated_user(client, settings)


def _seed_person(
    *,
    role: str = "user",
    status: str = "active",
    display_name: str | None = "Aigerim Seitova",
    created_at: datetime | None = None,
    **values: Any,
) -> UUID:
    """A users row without a session; the status is written directly as fixture data."""
    user_id = uuid4()

    async def command(session: Any) -> None:
        session.add(
            UserModel(
                id=user_id,
                role=role,
                status=status,
                display_name=display_name,
                date_of_birth=None if status == "deleted" else date(1995, 4, 2),
                city_id=None if status == "deleted" else SEED_CITY_ID,
                authorization_version=1,
                created_at=created_at or datetime.now(UTC),
                **values,
            )
        )
        await session.commit()

    run_db_operation(command)
    return user_id


def _stored(user_id: UUID) -> Any:
    async def read(session: Any) -> Any:
        return (
            await session.execute(select(UserModel).where(UserModel.id == user_id))
        ).scalar_one()

    return run_db_operation(read)


def _set_values(user_id: UUID, **values: Any) -> None:
    async def command(session: Any) -> None:
        row = await session.get(UserModel, user_id)
        for column, value in values.items():
            setattr(row, column, value)
        await session.commit()

    run_db_operation(command)


def _events(name: str) -> list[OutboxEventModel]:
    async def read(session: Any) -> list[OutboxEventModel]:
        return list(
            (
                await session.execute(select(OutboxEventModel).where(OutboxEventModel.name == name))
            ).scalars()
        )

    return run_db_operation(read)


def _get_public(
    client: TestClient, viewer: AuthenticatedUser, user_id: UUID | str, language: str = "ru"
) -> Any:
    headers = {**auth_headers(viewer.access_token), "Accept-Language": language}
    return client.get(f"/v1/users/{user_id}", headers=headers)


# --- public profile ----------------------------------------------------------------------------


def test_a_public_profile_shows_only_public_facts(
    client: TestClient, integration_settings: Any
) -> None:
    viewer = _viewer(client, integration_settings)
    person = _seed_person(
        gender="female",
        spoken_languages=["kk", "ru"],
        is_commercial=True,
        commercial_set_by="user",
        created_at=datetime(2025, 1, 1, tzinfo=UTC),
    )

    response = _get_public(client, viewer, person, language="en")

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "UserPublicProfileResponse")
    assert PRIVATE_KEYS.isdisjoint(body)
    assert body["user_id"] == str(person)
    assert body["display_name"] == "Aigerim Seitova"
    assert body["city"] == {"id": str(SEED_CITY_ID), "name": "Almaty"}
    assert body["interests"] == []
    assert body["spoken_languages"] == ["kk", "ru"]
    assert body["avatar"] is None
    assert body["cover"] is None
    assert body["is_commercial"] is True
    assert body["months_on_platform"] >= 22
    assert body["stats"] == {"events_created": 0, "events_attended": 0, "reputation": None}
    assert "1995" not in response.text


def test_the_city_name_follows_the_request_language(
    client: TestClient, integration_settings: Any
) -> None:
    viewer = _viewer(client, integration_settings)
    person = _seed_person()

    assert _get_public(client, viewer, person, "ru").json()["city"]["name"] == "Алматы"


def test_the_viewer_s_own_id_returns_the_public_view(
    client: TestClient, integration_settings: Any
) -> None:
    viewer = _viewer(client, integration_settings)

    response = _get_public(client, viewer, viewer.id)

    assert response.status_code == 200, response.text
    assert_matches_contract_schema(response.json(), "UserPublicProfileResponse")


def test_a_suspended_account_is_visible(client: TestClient, integration_settings: Any) -> None:
    viewer = _viewer(client, integration_settings)

    assert _get_public(client, viewer, _seed_person(status="suspended")).status_code == 200


@pytest.mark.parametrize("status", ["deletion_requested", "deleted"])
def test_a_deleted_or_pending_account_is_gone(
    client: TestClient, integration_settings: Any, status: str
) -> None:
    viewer = _viewer(client, integration_settings)
    person = _seed_person(
        status=status, display_name=None if status == "deleted" else "Aigerim Seitova"
    )

    response = _get_public(client, viewer, person)

    body = assert_error_response(response, status=410, error_code="USER_DELETED")
    assert "Aigerim" not in response.text
    assert body["message"] == "Удалённый пользователь"


@pytest.mark.parametrize(
    ("role", "status"),
    [("user", "banned"), ("moderator", "active"), ("super_admin", "active")],
)
def test_a_banned_or_staff_account_is_not_available(
    client: TestClient, integration_settings: Any, role: str, status: str
) -> None:
    viewer = _viewer(client, integration_settings)

    response = _get_public(client, viewer, _seed_person(role=role, status=status))

    assert_error_response(response, status=404, error_code="PROFILE_NOT_AVAILABLE")
    assert "Aigerim" not in response.text


def test_an_unknown_or_malformed_id(client: TestClient, integration_settings: Any) -> None:
    viewer = _viewer(client, integration_settings)

    assert_error_response(
        _get_public(client, viewer, uuid4()), status=404, error_code="PROFILE_NOT_AVAILABLE"
    )
    assert_error_response(
        _get_public(client, viewer, "not-a-uuid"), status=422, error_code="VALIDATION_FAILED"
    )


def test_an_owner_who_blocked_the_viewer_is_not_available(
    client: TestClient, integration_settings: Any
) -> None:
    viewer = _viewer(client, integration_settings)
    person = _seed_person()
    calls: list[tuple[UUID, UUID]] = []

    class BlockedViewer:
        async def has_blocked(self, blocker_id: UUID, blocked_id: UUID) -> bool:
            calls.append((blocker_id, blocked_id))
            return (blocker_id, blocked_id) == (person, viewer.id)

    application: Any = client.app
    application.dependency_overrides[get_block_reader] = BlockedViewer

    response = _get_public(client, viewer, person)

    assert_error_response(response, status=404, error_code="PROFILE_NOT_AVAILABLE")
    assert calls == [(person, viewer.id)]


def test_a_failing_stats_port_answers_dependency_unavailable(
    client: TestClient, integration_settings: Any
) -> None:
    viewer = _viewer(client, integration_settings)

    class FailingStats:
        async def get_stats(self, user_ids: Any) -> Any:
            raise DependencyUnavailableError("events")

    application: Any = client.app
    application.dependency_overrides[get_organizer_event_stats_reader] = FailingStats

    response = _get_public(client, viewer, _seed_person())

    own = client.get("/v1/users/me/profile", headers=auth_headers(viewer.access_token))

    assert_error_response(response, status=503, error_code="DEPENDENCY_UNAVAILABLE")
    assert_error_response(own, status=503, error_code="DEPENDENCY_UNAVAILABLE")
    assert "events_created" not in response.text


def test_reputation_appears_once_the_person_held_an_event(
    client: TestClient, integration_settings: Any
) -> None:
    viewer = _viewer(client, integration_settings)

    class HeldEvents:
        async def get_stats(self, user_ids: Any) -> Any:
            return {user_id: OrganizerEventStats(5, 2, 1, 1) for user_id in user_ids}

    application: Any = client.app
    application.dependency_overrides[get_organizer_event_stats_reader] = HeldEvents

    body = _get_public(client, viewer, _seed_person()).json()

    assert_matches_contract_schema(body, "UserPublicProfileResponse")
    assert body["stats"] == {
        "events_created": 5,
        "events_attended": 0,
        "reputation": {
            "events_held": 2,
            "attendance_rate_percent": None,
            "cancellations_90d": 1,
            "force_majeure_cancellations_90d": 1,
        },
    }


# --- own profile -------------------------------------------------------------------------------


def test_the_own_profile_adds_the_owner_only_parts(
    client: TestClient, integration_settings: Any
) -> None:
    viewer = _viewer(client, integration_settings)

    response = client.get("/v1/users/me/profile", headers=auth_headers(viewer.access_token))

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "UserOwnProfileResponse")
    assert body["user_id"] == str(viewer.id)
    assert body["gender"] is None
    assert body["commercial"] == {"is_commercial": False, "set_by": None}
    assert body["reliability"] == {"percent": None, "confirmations_counted": 0, "restriction": None}
    assert body["stats"]["reputation"] is None
    assert {"phone", "date_of_birth", "is_commercial"}.isdisjoint(body)


# --- profile edit ------------------------------------------------------------------------------


def _patch(client: TestClient, viewer: AuthenticatedUser, body: Any) -> Any:
    return client.patch(
        "/v1/users/me/profile", headers=auth_headers(viewer.access_token), json=body
    )


def test_the_edit_stores_the_trimmed_name_and_answers_the_own_profile(
    client: TestClient, integration_settings: Any
) -> None:
    viewer = _viewer(client, integration_settings)

    response = _patch(
        client,
        viewer,
        {"display_name": "  Aigerim  ", "spoken_languages": ["en", "other"], "gender": "female"},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "UserOwnProfileResponse")
    assert (body["display_name"], body["gender"]) == ("Aigerim", "female")
    assert body["spoken_languages"] == ["en", "other"]
    stored = _stored(viewer.id)
    assert (stored.display_name, stored.gender) == ("Aigerim", "female")
    assert stored.spoken_languages == ["en", "other"]
    assert stored.city_id == SEED_CITY_ID


SYNTHETIC_CATEGORY_ID = UUID("0c5d9d4e-6a51-4f43-9d0c-5b1f4a2e7c11")


def _add_category() -> None:
    """One active category row: `categories.json` ships empty (Q-E3-1); the tables are exempt
    from the per-test reset, so the test removes it."""

    async def command(session: Any) -> None:
        session.add(
            CategoryModel(
                id=SYNTHETIC_CATEGORY_ID,
                slug="hiking",
                name_ru="Хайкинг",
                name_kk="Хайкинг-kk",
                name_en="Hiking",
            )
        )
        await session.commit()

    run_db_operation(command)


def _remove_category() -> None:
    async def command(session: Any) -> None:
        await session.execute(
            delete(CategoryModel).where(CategoryModel.id == SYNTHETIC_CATEGORY_ID)
        )
        await session.commit()

    run_db_operation(command)


def test_the_edit_stores_valid_interests(client: TestClient, integration_settings: Any) -> None:
    viewer = _viewer(client, integration_settings)
    _add_category()
    try:
        response = _patch(
            client,
            viewer,
            {"interest_ids": [str(SYNTHETIC_CATEGORY_ID)], "spoken_languages": ["kk"]},
        )
    finally:
        _remove_category()

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "UserOwnProfileResponse")
    assert body["interests"] == [{"id": str(SYNTHETIC_CATEGORY_ID), "name": "Хайкинг"}]
    assert body["spoken_languages"] == ["kk"]
    stored = _stored(viewer.id)
    assert stored.interest_ids == [SYNTHETIC_CATEGORY_ID]
    assert stored.spoken_languages == ["kk"]
    assert stored.display_name == "Seed User"


def test_gender_null_clears_the_stored_gender(
    client: TestClient, integration_settings: Any
) -> None:
    viewer = _viewer(client, integration_settings)
    _set_values(viewer.id, gender="male")

    response = _patch(client, viewer, {"gender": None})

    assert response.status_code == 200, response.text
    assert_matches_contract_schema(response.json(), "UserOwnProfileResponse")
    assert response.json()["gender"] is None
    assert _stored(viewer.id).gender is None
    assert _stored(viewer.id).display_name == "Seed User"


def test_an_unknown_city_or_interest_is_refused_and_nothing_changes(
    client: TestClient, integration_settings: Any
) -> None:
    viewer = _viewer(client, integration_settings)

    city = _patch(client, viewer, {"city_id": str(uuid4()), "display_name": "Aigerim"})
    interests = _patch(client, viewer, {"interest_ids": [str(uuid4())]})

    city_body = assert_error_response(city, status=422, error_code="CATALOG_ITEM_INVALID")
    assert city_body["details"]["field_errors"][0]["field_name"] == "city_id"
    assert_error_response(interests, status=422, error_code="CATALOG_ITEM_INVALID")
    stored = _stored(viewer.id)
    assert (stored.display_name, stored.city_id, stored.interest_ids) == (
        "Seed User",
        SEED_CITY_ID,
        [],
    )


def test_a_name_outside_two_to_forty_after_the_trim_is_invalid(
    client: TestClient, integration_settings: Any
) -> None:
    viewer = _viewer(client, integration_settings)

    for name in ("  A  ", "A" * 41):
        assert_error_response(
            _patch(client, viewer, {"display_name": name}),
            status=422,
            error_code="INVALID_DISPLAY_NAME",
        )


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"display_name": None},
        {"city_id": None},
        {"interest_ids": None},
        {"spoken_languages": ["ru", "ru"]},
        {"spoken_languages": ["de"]},
        {"gender": "other"},
        {"avatar_media_id": str(uuid4())},
    ],
)
def test_a_malformed_edit_is_a_validation_error(
    client: TestClient, integration_settings: Any, body: Any
) -> None:
    viewer = _viewer(client, integration_settings)

    assert_error_response(_patch(client, viewer, body), status=422, error_code="VALIDATION_FAILED")


# --- Commercial badge --------------------------------------------------------------------------


def _put_commercial(client: TestClient, viewer: AuthenticatedUser, value: Any) -> Any:
    return client.put(
        "/v1/users/me/commercial",
        headers=auth_headers(viewer.access_token),
        json={"is_commercial": value},
    )


def test_turning_the_badge_on_records_the_user_and_emits_the_event(
    client: TestClient, integration_settings: Any
) -> None:
    viewer = _viewer(client, integration_settings)

    response = _put_commercial(client, viewer, True)

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "UserOwnProfileResponse")
    assert body["commercial"] == {"is_commercial": True, "set_by": "user"}
    stored = _stored(viewer.id)
    assert (stored.is_commercial, stored.commercial_set_by) == (True, "user")
    assert stored.commercial_set_at is not None
    (event,) = _events("users.user.commercial_changed")
    assert event.aggregate_id == viewer.id
    assert event.payload["user_id"] == str(viewer.id)
    assert event.payload["is_commercial"] is True
    assert event.payload["set_by"] == "user"
    viewer_two = _viewer(client, integration_settings)
    assert _get_public(client, viewer_two, viewer.id).json()["is_commercial"] is True


def test_the_current_value_writes_nothing_and_emits_nothing(
    client: TestClient, integration_settings: Any
) -> None:
    viewer = _viewer(client, integration_settings)
    before = _stored(viewer.id)

    response = _put_commercial(client, viewer, False)

    assert response.status_code == 200, response.text
    assert response.json()["commercial"] == {"is_commercial": False, "set_by": None}
    after = _stored(viewer.id)
    assert (after.updated_at, after.commercial_set_by, after.commercial_set_at) == (
        before.updated_at,
        None,
        None,
    )
    assert _events("users.user.commercial_changed") == []


def test_a_moderator_badge_cannot_be_cleared(client: TestClient, integration_settings: Any) -> None:
    viewer = _viewer(client, integration_settings)
    set_at = datetime(2026, 11, 1, tzinfo=UTC)
    _set_values(
        viewer.id, is_commercial=True, commercial_set_by="moderator", commercial_set_at=set_at
    )

    refused = _put_commercial(client, viewer, False)
    kept = _put_commercial(client, viewer, True)

    assert_error_response(refused, status=409, error_code="COMMERCIAL_SET_BY_MODERATOR")
    assert kept.json()["commercial"] == {"is_commercial": True, "set_by": "moderator"}
    stored = _stored(viewer.id)
    assert (stored.is_commercial, stored.commercial_set_by, stored.commercial_set_at) == (
        True,
        "moderator",
        set_at,
    )
    assert _events("users.user.commercial_changed") == []


def test_a_malformed_badge_request_is_a_validation_error(
    client: TestClient, integration_settings: Any
) -> None:
    viewer = _viewer(client, integration_settings)

    assert_error_response(
        _put_commercial(client, viewer, None), status=422, error_code="VALIDATION_FAILED"
    )


# --- PersonReader ------------------------------------------------------------------------------


def _reader(session: Any) -> UsersPersonReader:
    return UsersPersonReader(SqlAlchemyPeopleRepository(session), EmptyMediaReader())


def test_person_refs_of_active_pending_and_unknown_ids(integration_client: TestClient) -> None:
    active = _seed_person(display_name="Aigerim", is_commercial=True)
    pending = _seed_person(status="deletion_requested", display_name="Dana")
    erased = _seed_person(status="deleted", display_name=None)
    unknown = uuid4()

    async def read(session: Any) -> Any:
        return await _reader(session).get_person_refs([active, pending, unknown])

    refs = run_db_operation(read)

    assert set(refs) == {active, pending}
    assert (refs[active].display_name, refs[active].is_deleted) == ("Aigerim", False)
    assert refs[active].is_commercial is True
    assert (refs[pending].display_name, refs[pending].is_deleted) == ("Dana", True)
    assert refs[active].avatar is None

    async def read_erased(session: Any) -> Any:
        return await _reader(session).get_person_refs([erased])

    assert run_db_operation(read_erased)[erased].display_name == ""


def test_search_finds_active_app_users_by_display_name_only(
    integration_client: TestClient,
) -> None:
    best = _seed_person(display_name="Alina")
    other = _seed_person(display_name="Malina Ospanova")
    _seed_person(display_name="Alina Suspended", status="suspended")
    _seed_person(display_name="Alina Staff", role="moderator")
    _seed_person(display_name="Bolat")

    async def search(session: Any, query: str, offset: int = 0, limit: int = 10) -> Any:
        return await _reader(session).search_by_display_name(query, offset, limit)

    refs, total = run_db_operation(lambda session: search(session, "alina"))
    first_page, paged_total = run_db_operation(lambda session: search(session, "alina", 0, 1))
    wildcard, wildcard_total = run_db_operation(lambda session: search(session, "%"))
    underscore, _ = run_db_operation(lambda session: search(session, "A_ina"))
    blank = run_db_operation(lambda session: search(session, "   "))
    trimmed, _ = run_db_operation(lambda session: search(session, "  alina  "))

    assert [ref.user_id for ref in refs] == [best, other]
    assert total == 2
    assert ([ref.user_id for ref in first_page], paged_total) == ([best], 2)
    assert (list(wildcard), wildcard_total) == ([], 0)
    assert list(underscore) == []
    assert blank == ([], 0)
    assert [ref.user_id for ref in trimmed] == [best, other]
