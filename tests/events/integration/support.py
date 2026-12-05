"""Shared helpers of the events API integration tests: fake owners of the ports events
consumes (their modules are not built or their data is truncated between tests) and readers of
the outbox and history rows."""

from collections.abc import Mapping, Sequence
from typing import Any
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.common.contracts.catalogs import CatalogItemValue
from app.common.contracts.eligibility import OrganizerEligibility
from app.common.contracts.event_membership import EventParticipationCounts
from app.common.contracts.participation_terms import EventAudienceSnapshot
from app.common.contracts.text_screening import (
    ScreenedText,
    ScreeningResult,
    ScreeningVerdict,
    StopWordMatch,
)
from app.core.dependencies import (
    get_app_config_reader,
    get_catalog_reader,
    get_event_membership_reader,
    get_media_attachment_service,
    get_organizer_eligibility_reader,
    get_participation_terms_service,
    get_text_screening_service,
)
from app.core.outbox.models import OutboxEventModel
from app.modules.events.infrastructure.persistence.sqlalchemy_models import (
    EventStateTransitionModel,
)
from tests.integration_helpers import run_db_operation

CATEGORY_ID = uuid4()
CITY_ID = uuid4()

# `_events.md` payload keys.
PUBLISHED_KEYS = {
    "event_id", "organizer_id", "type", "occurred_at", "title", "category_id", "city_id",
    "start_at", "end_at", "capacity", "published_at", "via", "is_resume", "review_round",
    "post_review_flagged",
}  # fmt: skip
REVIEW_REQUESTED_KEYS = {
    "event_id", "organizer_id", "type", "occurred_at", "title", "reasons", "review_round",
    "is_resume", "requested_at", "target_due_at", "due_at", "always_review",
}  # fmt: skip


class FakeCatalogs:
    """Categories are empty in the seed until the catalogs epic (Q-E14-1)."""

    async def get_categories(
        self, ids: Sequence[UUID], language: str
    ) -> Mapping[UUID, CatalogItemValue]:
        return {CATEGORY_ID: CatalogItemValue(CATEGORY_ID, "Board games", "board-games", True)}

    async def get_cities(
        self, ids: Sequence[UUID], language: str
    ) -> Mapping[UUID, CatalogItemValue]:
        return {CITY_ID: CatalogItemValue(CITY_ID, "Almaty", "almaty", True)}

    async def get_districts(
        self, ids: Sequence[UUID], language: str
    ) -> Mapping[UUID, CatalogItemValue]:
        return {}

    async def get_default_city_id(self) -> UUID:
        return CITY_ID

    async def get_city_bbox(self, city_id: UUID) -> tuple[float, float, float, float] | None:
        return None

    async def get_district_center(self, district_id: UUID) -> tuple[float, float] | None:
        return None

    async def resolve_district(self, city_id: UUID, lat: float, lng: float) -> UUID | None:
        return None


class FakeEligibility:
    def __init__(self, *, phone_verified: bool = True, acknowledged: bool = True) -> None:
        self._status = OrganizerEligibility("active", phone_verified, acknowledged)

    async def get_eligibility(self, user_id: UUID) -> OrganizerEligibility:
        return self._status


class FakeScreening:
    def __init__(self, verdict: ScreeningVerdict = ScreeningVerdict.PASS) -> None:
        self.verdict = verdict

    async def screen(self, texts: Sequence[ScreenedText]) -> ScreeningResult:
        matches = (
            ()
            if self.verdict is ScreeningVerdict.PASS
            else (StopWordMatch("title", uuid4(), "term", "en", "clear"),)
        )
        return ScreeningResult(self.verdict, matches, "P19")


class FakeAppConfig:
    """The truncated test database holds no seeded parameter; the pilot flag is on."""

    async def get_bool(self, key: str) -> bool:
        return True

    async def get_int(self, key: str) -> int:
        raise AssertionError(key)


class FakeMembership:
    """Participations is not built: the interim reader reports nobody joined, so the edit rules
    that depend on people having joined get a reader that does."""

    def __init__(self, *, joined: int = 0, confirmed: int = 0) -> None:
        self.joined = joined
        self.confirmed = confirmed

    async def count_joined(self, event_id: UUID) -> int:
        return self.joined

    async def count_confirmations(self, event_id: UUID) -> int:
        return self.confirmed

    async def get_counts(self, event_ids: Sequence[UUID]) -> Mapping[UUID, Any]:
        return {
            event_id: EventParticipationCounts(
                event_id, self.joined, 0, self.confirmed, self.joined - self.confirmed, 0, 0
            )
            for event_id in event_ids
        }


class FakeMediaAttachment:
    """Media is not built: records which files were claimed and released."""

    def __init__(self) -> None:
        self.attached: list[UUID] = []
        self.released: list[UUID] = []

    async def attach(
        self,
        session: Any,
        owner_id: UUID,
        media_ids: Sequence[UUID],
        purpose: str,
        owner_module: str,
        ref_id: UUID | None = None,
    ) -> Mapping[UUID, Any]:
        self.attached.extend(media_ids)
        return {}

    async def release(
        self, session: Any, media_ids: Sequence[UUID], owner_module: str, ref_id: UUID | None = None
    ) -> None:
        self.released.extend(media_ids)


class FakeTerms:
    """Participations is not built: records the calls and returns a chosen audience."""

    def __init__(self) -> None:
        self.joined: tuple[UUID, ...] = ()
        self.waitlisted: tuple[UUID, ...] = ()
        self.joinable_calls: list[tuple[bool, str]] = []

    def _audience(self) -> EventAudienceSnapshot:
        return EventAudienceSnapshot(self.joined, self.waitlisted, ())

    async def apply_event_terms(self, *arguments: Any) -> EventAudienceSnapshot:
        return self._audience()

    async def set_joinable(
        self, session: Any, event_id: UUID, joinable: bool, reason: str
    ) -> EventAudienceSnapshot:
        self.joinable_calls.append((joinable, reason))
        return self._audience()


class Owners:
    def __init__(self, client: TestClient) -> None:
        self._overrides = client.app.dependency_overrides  # type: ignore[attr-defined]
        self.eligibility = FakeEligibility()
        self.screening = FakeScreening()
        self.membership = FakeMembership()
        self.media = FakeMediaAttachment()
        self.terms = FakeTerms()
        self._overrides[get_catalog_reader] = lambda: FakeCatalogs()
        self._overrides[get_app_config_reader] = lambda: FakeAppConfig()
        self._overrides[get_organizer_eligibility_reader] = lambda: self.eligibility
        self._overrides[get_text_screening_service] = lambda: self.screening
        self._overrides[get_event_membership_reader] = lambda: self.membership
        self._overrides[get_media_attachment_service] = lambda: self.media
        self._overrides[get_participation_terms_service] = lambda: self.terms

    def remove(self) -> None:
        for dependency in (
            get_app_config_reader,
            get_catalog_reader,
            get_organizer_eligibility_reader,
            get_text_screening_service,
            get_event_membership_reader,
            get_media_attachment_service,
            get_participation_terms_service,
        ):
            self._overrides.pop(dependency, None)


def outbox_rows(event_id: str) -> list[tuple[str, dict[str, Any]]]:
    async def query(session: Any) -> list[tuple[str, dict[str, Any]]]:
        rows = await session.execute(
            select(OutboxEventModel)
            .where(OutboxEventModel.payload["event_id"].astext == event_id)
            .order_by(OutboxEventModel.aggregate_seq)
        )
        # Job requests (participations' start job and promotion) are not events of the event.
        return [
            (row.name, dict(row.payload))
            for row in rows.scalars()
            if not row.name.startswith("job:")
        ]

    return run_db_operation(query)


def transitions(event_id: str) -> list[tuple[str | None, str, str]]:
    async def query(session: Any) -> list[tuple[str | None, str, str]]:
        rows = await session.execute(
            select(EventStateTransitionModel).where(
                EventStateTransitionModel.event_id == UUID(event_id)
            )
        )
        return [(row.from_state, row.to_state, row.actor_kind) for row in rows.scalars()]

    return run_db_operation(query)


DELETED_KEYS = {"event_id", "organizer_id", "type", "occurred_at", "deleted_at"}


CHANGED_KEYS = {
    "event_id", "organizer_id", "type", "occurred_at", "changed_fields", "old", "new",
    "schedule_or_place_changed", "capacity_old", "capacity_new", "joined_user_ids",
    "waitlisted_user_ids", "changed_at",
}  # fmt: skip
HIDDEN_KEYS = {
    "event_id", "organizer_id", "type", "occurred_at", "reason_kind", "reason", "case_id",
    "action_id", "matched_stop_word_ids", "joined_user_ids", "waitlisted_user_ids", "hidden_at",
}  # fmt: skip

CANCELLED_KEYS = {
    "event_id", "organizer_id", "type", "occurred_at", "previous_state", "reason_code",
    "reason_text", "cancelled_by", "counted_in_reputation", "start_at", "joined_user_ids",
    "waitlisted_user_ids", "cancelled_at",
}  # fmt: skip
