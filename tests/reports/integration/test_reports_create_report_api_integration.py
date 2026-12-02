"""`reports_list_categories` and `reports_create_report` through the real app, database, outbox
and auth (reports.yaml; BRQ-11 S1, R1-R4, A2-A7, A9, AC1, AC2, AC4)."""

from collections.abc import Callable, Collection, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.contracts.media import MediaImageValue
from app.core.dependencies import get_media_attachment_service
from app.core.outbox.models import OutboxEventModel
from app.modules.reports.infrastructure.persistence.sqlalchemy_models import (
    ReportCaseEvidenceModel,
    ReportCaseGroupModel,
    ReportCaseModel,
    ReportCaseStatusHistoryModel,
    ReportTargetSnapshotModel,
)
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.geo.integration.geo_support import headers_for, new_user
from tests.integration_helpers import AuthenticatedUser, run_db_operation

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]


def _body(target_id: UUID | None, **overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "target_type": "user",
        "target_id": None if target_id is None else str(target_id),
        "category": "r6",
        "description": "This person keeps writing to me after I asked them to stop.",
        "evidence_media_ids": [],
        "happened_offline": False,
        "offline_date": None,
        "contact_allowed": True,
        "is_depicted_person": False,
    }
    body.update(overrides)
    return body


def _post(
    client: TestClient, user: AuthenticatedUser, body: dict[str, Any], key: UUID | None = None
) -> Any:
    return client.post(
        "/v1/reports",
        json=body,
        headers={**headers_for(user), "Idempotency-Key": str(key or uuid4())},
    )


def _query(_maker: SessionMaker, work: Callable[[AsyncSession], Any]) -> Any:
    """Run `work` on a fresh engine: a pooled connection cannot outlive its event loop."""
    return run_db_operation(work)


class _AcceptingMedia:
    def __init__(self) -> None:
        self.attached: list[tuple[UUID, tuple[UUID, ...], UUID | None]] = []

    async def attach(
        self,
        session: AsyncSession,
        owner_id: UUID,
        media_ids: Sequence[UUID],
        purpose: str,
        owner_module: str,
        ref_id: UUID | None = None,
    ) -> Mapping[UUID, MediaImageValue]:
        self.attached.append((owner_id, tuple(media_ids), ref_id))
        return {}

    async def release(
        self,
        session: AsyncSession,
        media_ids: Sequence[UUID],
        owner_module: str,
        ref_id: UUID | None = None,
    ) -> None:
        return None

    async def retain(
        self, session: AsyncSession, media_ids: Collection[UUID], until: datetime, reason: str
    ) -> None:
        return None


# --- reports_list_categories ---


def test_a_guest_lists_the_categories_of_a_target_type(integration_client: TestClient) -> None:
    response = integration_client.get(
        "/v1/reports/categories", params={"target_type": "event"}, headers={"Accept-Language": "en"}
    )

    assert response.status_code == 200
    body = response.json()
    assert_matches_contract_schema(body, "ReportCategoryPageResponse")
    codes = [item["code"] for item in body["items"]]
    assert codes == [
        "r1",
        "r2",
        "r3",
        "r4",
        "r5",
        "r6",
        "r7",
        "r8",
        "r9",
        "r11",
        "r14",
        "r16",
        "r17",
    ]
    flagged = {i["code"] for i in body["items"] if i["shows_emergency_hint"]}
    assert flagged == {"r1"}
    assert body["items"][0]["label"] == "Threat or dangerous behavior"


def test_the_categories_are_localized_and_r13_allows_the_image_rights_claim(
    integration_client: TestClient,
) -> None:
    body = integration_client.get(
        "/v1/reports/categories",
        params={"target_type": "avatar"},
        headers={"Accept-Language": "ru"},
    ).json()

    by_code = {item["code"]: item for item in body["items"]}
    assert "r10" not in by_code
    assert by_code["r13"]["allows_image_rights_claim"] is True
    assert by_code["r13"]["label"] == "Моё изображение без согласия"
    assert by_code["r5"]["allows_image_rights_claim"] is False


def test_a_bad_target_type_or_sort_key_is_a_validation_error(
    integration_client: TestClient,
) -> None:
    assert (
        integration_client.get("/v1/reports/categories", params={"target_type": "x"}).status_code
        == 422
    )
    assert_error_response(
        integration_client.get(
            "/v1/reports/categories", params={"target_type": "event", "sort_key": "name"}
        ),
        status=422,
        error_code="INVALID_SORT_KEY",
    )


# --- reports_create_report ---


def test_a_report_gets_a_case_number_a_deadline_and_every_row(
    integration_client: TestClient,
    integration_settings: Any,
    integration_session_maker: SessionMaker,
) -> None:
    reporter = new_user(integration_client, integration_settings)
    target = new_user(integration_client, integration_settings)

    response = _post(integration_client, reporter, _body(target.id))

    assert response.status_code == 201
    body = response.json()
    assert_matches_contract_schema(body, "ReportCaseCreatedResponse")
    assert body["kind"] == "report" and body["status"] == "received"
    assert body["is_existing"] is False and body["review_due_at"] is None
    assert body["case_number"].startswith(f"KZ-{datetime.now(UTC).year}-")
    created = datetime.fromisoformat(body["created_at"])
    assert datetime.fromisoformat(body["due_at"]) - created == timedelta(days=20)

    async def rows(session: AsyncSession) -> tuple[Any, ...]:
        case = (await session.execute(select(ReportCaseModel))).scalar_one()
        snapshot = (await session.execute(select(ReportTargetSnapshotModel))).scalar_one()
        history = (await session.execute(select(ReportCaseStatusHistoryModel))).scalars().all()
        events = (
            (
                await session.execute(
                    select(OutboxEventModel).where(OutboxEventModel.name == "reports.case.created")
                )
            )
            .scalars()
            .all()
        )
        return case, snapshot, history, events

    case, snapshot, history, events = _query(integration_session_maker, rows)
    assert case.reporter_user_id == reporter.id and case.target_owner_user_id == target.id
    assert (case.severity, case.status, case.source, case.kind) == (
        "s2",
        "received",
        "app",
        "report",
    )
    assert case.snapshot_id == snapshot.id and snapshot.owner_user_id == target.id
    assert snapshot.target_id == target.id and snapshot.title
    assert [h.status for h in history] == ["received"]
    assert case.triage_due_at - case.created_at == timedelta(hours=24)
    assert len(events) == 1 and events[0].aggregate_id == case.id
    assert events[0].payload["reporter_user_id"] == str(reporter.id)
    assert "description" not in events[0].payload


def test_the_same_report_again_returns_the_open_case(
    integration_client: TestClient,
    integration_settings: Any,
    integration_session_maker: SessionMaker,
) -> None:
    reporter = new_user(integration_client, integration_settings)
    target = new_user(integration_client, integration_settings)
    first = _post(integration_client, reporter, _body(target.id))

    second = _post(integration_client, reporter, _body(target.id))

    assert (first.status_code, second.status_code) == (201, 200)
    assert second.json()["is_existing"] is True
    assert second.json()["case_id"] == first.json()["case_id"]
    count = _query(
        integration_session_maker,
        lambda s: s.scalar(select(func.count()).select_from(ReportCaseModel)),
    )
    assert count == 1
    # Another category on the same target is a new case.
    other = _post(integration_client, reporter, _body(target.id, category="r7"))
    assert other.status_code == 201 and other.json()["case_id"] != first.json()["case_id"]


def test_a_replay_with_the_same_key_returns_the_first_answer(
    integration_client: TestClient,
    integration_settings: Any,
    integration_session_maker: SessionMaker,
) -> None:
    reporter = new_user(integration_client, integration_settings)
    target = new_user(integration_client, integration_settings)
    key = uuid4()
    body = _body(target.id)

    first = _post(integration_client, reporter, body, key)
    replay = _post(integration_client, reporter, body, key)

    assert (first.status_code, replay.status_code) == (201, 201)
    assert replay.json() == first.json()
    assert_error_response(
        _post(integration_client, reporter, _body(target.id, category="r7"), key),
        status=409,
        error_code="IDEMPOTENCY_KEY_REUSED",
    )
    count = _query(
        integration_session_maker,
        lambda s: s.scalar(select(func.count()).select_from(ReportCaseModel)),
    )
    assert count == 1


def test_a_second_reporter_on_one_target_groups_both_cases(
    integration_client: TestClient,
    integration_settings: Any,
    integration_session_maker: SessionMaker,
) -> None:
    first_reporter = new_user(integration_client, integration_settings)
    second_reporter = new_user(integration_client, integration_settings)
    third_reporter = new_user(integration_client, integration_settings)
    target = new_user(integration_client, integration_settings)

    _post(integration_client, first_reporter, _body(target.id))
    group_after_one = _query(
        integration_session_maker,
        lambda s: s.scalar(select(func.count()).select_from(ReportCaseGroupModel)),
    )
    _post(integration_client, second_reporter, _body(target.id, category="r7"))
    _post(integration_client, third_reporter, _body(target.id))

    async def rows(session: AsyncSession) -> tuple[Any, ...]:
        groups = (await session.execute(select(ReportCaseGroupModel))).scalars().all()
        cases = (await session.execute(select(ReportCaseModel))).scalars().all()
        return groups, cases

    groups, cases = _query(integration_session_maker, rows)
    assert group_after_one == 0
    assert len(groups) == 1 and groups[0].kind == "target" and groups[0].status == "open"
    assert (groups[0].target_id, groups[0].subject_user_id) == (target.id, target.id)
    assert {c.group_id for c in cases} == {groups[0].id}
    assert groups[0].nearest_due_at == min(c.due_at for c in cases)


def test_a_report_about_the_platform_has_no_target(
    integration_client: TestClient,
    integration_settings: Any,
    integration_session_maker: SessionMaker,
) -> None:
    reporter = new_user(integration_client, integration_settings)

    response = _post(
        integration_client,
        reporter,
        _body(None, target_type="platform", category="r15"),
    )

    assert response.status_code == 201
    case = _query(integration_session_maker, lambda s: s.scalar(select(ReportCaseModel)))
    assert (case.target_id, case.snapshot_id, case.severity) == (None, None, None)
    assert case.triage_due_at - case.created_at == timedelta(hours=48)


def test_refusals_carry_their_contract_codes(
    integration_client: TestClient, integration_settings: Any
) -> None:
    reporter = new_user(integration_client, integration_settings)
    target = new_user(integration_client, integration_settings)
    today = datetime.now(UTC).date()
    cases: list[tuple[dict[str, Any], int, str]] = [
        (_body(reporter.id), 403, "CANNOT_REPORT_OWN_CONTENT"),
        (_body(uuid4()), 404, "REPORT_TARGET_NOT_FOUND"),
        (_body(target.id, category="r15"), 422, "REPORT_CATEGORY_NOT_ALLOWED"),
        (_body(target.id, category="r10"), 422, "REPORT_CATEGORY_NOT_ALLOWED"),
        (_body(None), 422, "REPORT_TARGET_ID_REQUIRED"),
        (_body(target.id, happened_offline=True), 422, "REPORT_OFFLINE_DATE_REQUIRED"),
        (
            _body(target.id, happened_offline=True, offline_date=str(today + timedelta(days=2))),
            422,
            "REPORT_OFFLINE_DATE_REQUIRED",
        ),
        (_body(target.id, is_depicted_person=True), 422, "REPORT_IMAGE_RIGHTS_TARGET_INVALID"),
        (
            _body(target.id, evidence_media_ids=[str(uuid4())]),
            422,
            "REPORT_EVIDENCE_INVALID",
        ),
    ]

    for body, status, code in cases:
        assert_error_response(
            _post(integration_client, reporter, body), status=status, error_code=code
        )


def test_an_offline_report_stores_its_date(
    integration_client: TestClient,
    integration_settings: Any,
    integration_session_maker: SessionMaker,
) -> None:
    reporter = new_user(integration_client, integration_settings)
    target = new_user(integration_client, integration_settings)
    day = datetime.now(UTC).date()

    response = _post(
        integration_client,
        reporter,
        _body(target.id, happened_offline=True, offline_date=str(day)),
    )

    assert response.status_code == 201
    case = _query(integration_session_maker, lambda s: s.scalar(select(ReportCaseModel)))
    assert (case.happened_offline, case.offline_date, case.contact_allowed) == (True, day, True)


def test_evidence_is_attached_to_the_case_and_linked(
    integration_client: TestClient,
    integration_settings: Any,
    integration_session_maker: SessionMaker,
) -> None:
    media = _AcceptingMedia()
    integration_client.app.dependency_overrides[get_media_attachment_service] = lambda: media  # type: ignore[attr-defined]
    reporter = new_user(integration_client, integration_settings)
    target = new_user(integration_client, integration_settings)
    evidence = [uuid4(), uuid4()]

    response = _post(
        integration_client,
        reporter,
        _body(target.id, evidence_media_ids=[str(m) for m in evidence]),
    )

    assert response.status_code == 201
    case_id = UUID(response.json()["case_id"])
    assert media.attached == [(reporter.id, tuple(evidence), case_id)]
    links = _query(
        integration_session_maker,
        lambda s: s.execute(
            select(ReportCaseEvidenceModel).order_by(ReportCaseEvidenceModel.position)
        ),
    )
    assert [(row.media_id, row.position) for row in links.scalars()] == [
        (evidence[0], 1),
        (evidence[1], 2),
    ]


def test_the_request_is_validated_and_needs_a_token_and_a_key(
    integration_client: TestClient, integration_settings: Any
) -> None:
    reporter = new_user(integration_client, integration_settings)
    target = new_user(integration_client, integration_settings)

    assert_error_response(
        integration_client.post("/v1/reports", json=_body(target.id)),
        status=401,
        error_code="INVALID_TOKEN",
    )
    no_key = integration_client.post(
        "/v1/reports", json=_body(target.id), headers=headers_for(reporter)
    )
    assert no_key.status_code == 422
    for bad in (
        _body(target.id, description="too short"),
        _body(target.id, description="x" * 1001),
        _body(target.id, evidence_media_ids=[str(uuid4())] * 2),
        _body(target.id, evidence_media_ids=[str(uuid4()) for _ in range(4)]),
    ):
        assert _post(integration_client, reporter, bad).status_code == 422


def test_concurrent_duplicate_reports_leave_one_case(
    integration_client: TestClient,
    integration_settings: Any,
    integration_session_maker: SessionMaker,
) -> None:
    from concurrent.futures import ThreadPoolExecutor

    reporter = new_user(integration_client, integration_settings)
    target = new_user(integration_client, integration_settings)

    with ThreadPoolExecutor(max_workers=4) as pool:
        responses = list(
            pool.map(lambda _: _post(integration_client, reporter, _body(target.id)), range(4))
        )

    assert sorted(r.status_code for r in responses) == [200, 200, 200, 201]
    assert len({r.json()["case_id"] for r in responses}) == 1
    count = _query(
        integration_session_maker,
        lambda s: s.scalar(select(func.count()).select_from(ReportCaseModel)),
    )
    assert count == 1
