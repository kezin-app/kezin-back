"""An unfounded image-rights claim gives the photo back (BRQ-11 S5, R8; BRQ-13 A18, D-39): the
report hides it, the `no_violation_found` reply restores it through the real reports, media and
notification subscribers, and the finalize job never removes it."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app.common.events.envelope import EventEnvelope
from app.core.dependencies import build_event_registry, build_subscribers
from app.core.outbox.models import OutboxEventModel
from app.core.outbox.store import OutboxStore
from app.modules.media.infrastructure.persistence.sqlalchemy_models import MediaObjectModel
from app.modules.notifications.infrastructure.persistence.sqlalchemy_models import (
    NotificationModel,
)
from app.modules.reports.application.use_cases.finalize_photo_decisions import (
    FinalizePhotoDecisionsUseCase,
)
from app.modules.reports.infrastructure.persistence.sqlalchemy_models import (
    ModerationActionModel,
    ReportCaseModel,
    ReportReplyTemplateModel,
)
from app.modules.reports.infrastructure.persistence.sqlalchemy_moderation_action_repository import (
    SqlAlchemyModerationActionRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import UserModel
from tests.auth.staff_harness import Staff
from tests.events.read_side_support import ALMATY_ID, category_id
from tests.factories.events import make_photo, seed_event
from tests.geo.integration.geo_support import headers_for, new_user
from tests.integration_helpers import AuthenticatedUser, auth_headers, run_db_operation
from tests.media.integration.test_media_schema_integration import _media

pytestmark = pytest.mark.integration

__all__ = ["category_id"]

CASES = "/v1/admin/reports/cases"
ACTIONS = "/v1/admin/reports/actions"


@dataclass
class Photo:
    media_id: UUID
    target_type: str
    owner: AuthenticatedUser
    event_id: UUID | None = None


def _ready(owner_id: UUID, purpose: str) -> MediaObjectModel:
    now = datetime.now(UTC)
    return _media(
        owner_user_id=owner_id,
        purpose=purpose,
        status="ready",
        object_key=f"public/{purpose}/{uuid4().hex}.jpg",
        stored_content_type="image/jpeg",
        width=40,
        height=30,
        ready_at=now,
    )


def _photo(
    client: TestClient, settings: Any, target_type: str, category: UUID | None = None
) -> Photo:
    owner = new_user(client, settings)
    purpose = {"avatar": "avatar", "cover_photo": "cover", "photo": "event_photo"}[target_type]
    media = _ready(owner.id, purpose)

    async def seed(session: Any) -> UUID | None:
        session.add(media)
        await session.flush()
        event_id = None
        if target_type == "photo":
            event = await seed_event(
                session,
                organizer_id=owner.id,
                category_id=category,
                city_id=ALMATY_ID,
                start_at=datetime.now(UTC) + timedelta(days=3),
            )
            session.add(make_photo(event.id, media_id=media.id))
            event_id = event.id
        else:
            column = "avatar_media_id" if target_type == "avatar" else "cover_media_id"
            await session.execute(
                update(UserModel).where(UserModel.id == owner.id).values({column: media.id})
            )
        await session.commit()
        return event_id

    media_id = media.id
    event_id = run_db_operation(seed)
    return Photo(media_id, target_type, owner, event_id)


def _claim(client: TestClient, settings: Any, photo: Photo) -> UUID:
    """An R13 objection by a new depicted person; the case id."""
    reporter = new_user(client, settings)
    response = client.post(
        "/v1/reports",
        headers={**headers_for(reporter), "Idempotency-Key": str(uuid4())},
        json={
            "target_type": photo.target_type,
            "target_id": str(photo.media_id),
            "category": "r13",
            "description": "That is me in the picture.",
            "evidence_media_ids": [],
            "happened_offline": False,
            "offline_date": None,
            "contact_allowed": True,
            "is_depicted_person": True,
        },
    )
    assert response.status_code == 201, response.text
    return UUID(response.json()["case_id"])


def _staff(client: TestClient) -> dict[str, str]:
    response = Staff("moderator").sign_in(client)
    assert response.status_code == 200
    return auth_headers(response.json()["access_token"])


def _reply(
    client: TestClient,
    headers: dict[str, str],
    case_id: UUID,
    *,
    outcome: str = "no_violation_found",
    apply_to_group: bool = False,
) -> None:
    async def template(session: Any) -> UUID:
        model = ReportReplyTemplateModel
        return (
            await session.execute(
                select(model.id)
                .where(model.code == f"report_reply_{outcome}", model.is_active.is_(True))
                .order_by(model.version.desc())
                .limit(1)
            )
        ).scalar_one()

    response = client.post(
        f"{CASES}/{case_id}/reply",
        headers=headers,
        json={
            "outcome": outcome,
            "template_id": str(run_db_operation(template)),
            "reply_text": "We looked at your report.",
            "apply_to_group": apply_to_group,
            "is_bad_faith": False,
        },
    )
    assert response.status_code == 200, response.text


class Dispatch:
    """Deliver the pending moderation events of one image to media and notifications."""

    def __init__(self, media_id: UUID) -> None:
        self.media_id = media_id
        self.delivered: set[UUID] = set()

    def __call__(self) -> list[str]:
        async def deliver(session: Any) -> list[str]:
            rows = (
                await session.execute(
                    select(OutboxEventModel)
                    .where(
                        OutboxEventModel.name.like("reports.moderation_action.%"),
                        OutboxEventModel.payload["target_id"].astext == str(self.media_id),
                    )
                    .order_by(OutboxEventModel.occurred_at, OutboxEventModel.aggregate_seq)
                )
            ).scalars()
            events = [
                EventEnvelope(
                    outbox_id=row.outbox_id,
                    name=row.name,
                    version=row.version,
                    occurred_at=row.occurred_at,
                    aggregate_type=row.aggregate_type,
                    aggregate_id=row.aggregate_id,
                    aggregate_seq=row.aggregate_seq,
                    payload=dict(row.payload),
                )
                for row in rows
                if row.outbox_id not in self.delivered
            ]
            for event in events:
                for subscriber in build_subscribers():
                    if (subscriber.event_name, subscriber.event_version) == (
                        event.name,
                        event.version,
                    ) and subscriber.name.split(".")[0] in {"media", "notifications"}:
                        await subscriber.handle(event, session)
                self.delivered.add(event.outbox_id)
            await session.commit()
            return [event.name.rsplit(".", 1)[1] for event in events]

        return run_db_operation(deliver)


def _visibility(photo: Photo) -> tuple[str, UUID | None]:
    async def read(session: Any) -> tuple[str, UUID | None]:
        row = await session.get(MediaObjectModel, photo.media_id)
        return row.visibility, row.hidden_by_action_id

    return run_db_operation(read)


def _shown_to_its_owner(client: TestClient, photo: Photo) -> bool:
    headers = headers_for(photo.owner)
    if photo.event_id is not None:
        response = client.get(f"/v1/events/{photo.event_id}", headers=headers)
        assert response.status_code == 200, response.text
        return str(photo.media_id) in [item["media_id"] for item in response.json()["photos"]]
    response = client.get("/v1/users/me/profile", headers=headers)
    assert response.status_code == 200, response.text
    image = response.json()["avatar" if photo.target_type == "avatar" else "cover"]
    return image is not None and image["media_id"] == str(photo.media_id)


def _finalize_after_the_appeal_window(photo: Photo) -> int:
    async def run(session: Any) -> int:
        await session.execute(
            update(ModerationActionModel)
            .where(
                ModerationActionModel.target_id == photo.media_id,
                ModerationActionModel.appeal_until.is_not(None),
            )
            .values(appeal_until=datetime.now(UTC) - timedelta(minutes=1))
        )
        await FinalizePhotoDecisionsUseCase(
            SqlAlchemyModerationActionRepository(session),
            OutboxStore(session, build_event_registry()),
            session,
        ).execute()
        await session.commit()
        return len(
            (
                await session.execute(
                    select(ModerationActionModel.id).where(
                        ModerationActionModel.target_id == photo.media_id,
                        ModerationActionModel.finalized_emitted_at.is_not(None),
                    )
                )
            ).all()
        )

    return run_db_operation(run)


def _notices(photo: Photo) -> list[str]:
    async def read(session: Any) -> list[str]:
        rows = await session.execute(
            select(NotificationModel.variant).where(NotificationModel.user_id == photo.owner.id)
        )
        return sorted(str(variant) for variant in rows.scalars())

    return run_db_operation(read)


@pytest.mark.parametrize("target_type", ["avatar", "cover_photo", "photo"])
def test_no_violation_found_gives_the_photo_back_and_keeps_it(
    integration_client: TestClient,
    integration_settings: Any,
    category_id: UUID,
    target_type: str,
) -> None:
    photo = _photo(integration_client, integration_settings, target_type, category_id)
    dispatch = Dispatch(photo.media_id)
    case_id = _claim(integration_client, integration_settings, photo)
    assert dispatch() == ["applied"]
    assert _visibility(photo)[0] == "hidden"
    assert not _shown_to_its_owner(integration_client, photo)

    _reply(integration_client, _staff(integration_client), case_id)

    assert dispatch() == ["reverted"]
    assert _visibility(photo) == ("visible", None)
    assert _shown_to_its_owner(integration_client, photo)
    assert _notices(photo) == ["applied", "reversed"]
    assert _finalize_after_the_appeal_window(photo) == 0
    assert dispatch() == []


def test_two_claims_keep_the_photo_hidden_until_both_are_answered(
    integration_client: TestClient, integration_settings: Any
) -> None:
    photo = _photo(integration_client, integration_settings, "avatar")
    dispatch = Dispatch(photo.media_id)
    first = _claim(integration_client, integration_settings, photo)
    second = _claim(integration_client, integration_settings, photo)
    assert dispatch() == ["applied", "applied"]
    headers = _staff(integration_client)

    _reply(integration_client, headers, first)

    assert dispatch() == []
    assert _visibility(photo)[0] == "hidden"
    assert _finalize_after_the_appeal_window(photo) == 0

    _reply(integration_client, headers, second)

    assert dispatch() == ["reverted", "reverted"]
    assert _visibility(photo) == ("visible", None)
    assert _shown_to_its_owner(integration_client, photo)
    assert _notices(photo) == ["applied", "applied", "reversed", "reversed"]
    assert _finalize_after_the_appeal_window(photo) == 0


def test_one_grouped_reply_restores_an_event_photo_hidden_twice(
    integration_client: TestClient, integration_settings: Any, category_id: UUID
) -> None:
    photo = _photo(integration_client, integration_settings, "photo", category_id)
    dispatch = Dispatch(photo.media_id)
    first = _claim(integration_client, integration_settings, photo)
    _claim(integration_client, integration_settings, photo)
    dispatch()

    _reply(integration_client, _staff(integration_client), first, apply_to_group=True)

    assert dispatch() == ["reverted", "reverted"]
    assert _visibility(photo) == ("visible", None)
    assert _shown_to_its_owner(integration_client, photo)


def test_a_hide_staff_applied_is_not_touched(
    integration_client: TestClient, integration_settings: Any
) -> None:
    photo = _photo(integration_client, integration_settings, "avatar")
    dispatch = Dispatch(photo.media_id)
    case_id = _claim(integration_client, integration_settings, photo)
    headers = _staff(integration_client)
    hidden = integration_client.post(
        ACTIONS,
        headers={**headers, "Idempotency-Key": str(uuid4())},
        json={
            "case_id": str(case_id),
            "action_type": "hide_profile_photo",
            "target_type": "avatar",
            "target_id": str(photo.media_id),
            "rule_code": "P1",
            "reason": "The picture breaks the profile rules.",
            "severity": "s3",
            "restriction_kind": None,
            "duration_days": None,
            "is_interim": False,
            "is_suspected_minor": False,
            "reverts_action_id": None,
            "automated_decision_id": None,
            "evidence_ref": None,
            "authority_order_ref": None,
            "expected_target_state": None,
            "review_round": None,
        },
    )
    assert hidden.status_code == 201, hidden.text
    dispatch()

    _reply(integration_client, headers, case_id)

    assert dispatch() == []
    assert _visibility(photo)[0] == "hidden"

    async def statuses(session: Any) -> list[str]:
        rows = await session.execute(
            select(ReportCaseModel.status).where(ReportCaseModel.id == case_id)
        )
        return list(rows.scalars())

    assert run_db_operation(statuses) == ["answered"]
