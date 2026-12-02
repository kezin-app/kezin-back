from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.media import MediaAttachmentService
from app.common.contracts.participation_terms import (
    CapacityBelowParticipantsError,
    EventAudienceSnapshot,
    ParticipationTermsService,
)
from app.common.contracts.text_screening import ScreeningVerdict, TextScreeningService
from app.common.events.outbox import EventOutbox
from app.common.localization.service import translate
from app.modules.events.application.dto import (
    EventLocationChoice,
    EventUpdateResult,
    EventViewReaders,
    HideTransition,
    ResolvedLocation,
    TransitionActor,
    Unset,
    UpdateEventCommand,
    pick,
)
from app.modules.events.application.operations.apply_event_edit_operation import (
    EditedEvent,
    apply_event_edit,
)
from app.modules.events.application.operations.build_event_organizer_view_operation import (
    build_event_organizer_view,
)
from app.modules.events.application.operations.load_authored_event_operation import (
    load_authored_event,
)
from app.modules.events.application.operations.replace_event_photos_operation import (
    replace_event_photos,
)
from app.modules.events.application.operations.resolve_event_location_operation import (
    resolve_event_location,
)
from app.modules.events.application.operations.screen_event_text_operation import (
    screen_event_text,
)
from app.modules.events.application.operations.transition_event_operation import transition_event
from app.modules.events.domain.entities import Event, EventChange
from app.modules.events.domain.enums import ActorKind, EventState, UpdateOutcome
from app.modules.events.domain.events import event_changed_event
from app.modules.events.domain.exceptions import (
    EventAlreadyStartedError,
    EventCapacityBelowParticipantsError,
    EventNotEditableError,
    EventRestrictionAfterJoinError,
)
from app.modules.events.domain.interfaces.repositories import (
    EventLifecycleRepository,
    UnitOfWork,
)
from app.modules.events.domain.rules.author_actions import EDITABLE_STATES
from app.modules.events.domain.rules.edit_rules import (
    capacity_fits_joined,
    is_near_start,
    restriction_is_tightened,
)

_NO_AUDIENCE = EventAudienceSnapshot(
    joined_user_ids=(), waitlisted_user_ids=(), pending_user_ids=()
)
_CHANGE_FIELDS = ("start_at", "end_at", "location", "meeting_point")


class UpdateEventUseCase:
    """`events_update_event` (events.yaml; BRQ-04 S2, S5.1, R2-R8, A8, A9, A16, A19, AC5, AC6;
    BRQ-05 A8, R6).

    Order: one clock reading; the `events` row lock and the author check; the state and start
    guards; the field rules; the capacity and restriction rules against the joined count;
    re-screening of changed text; photos; the content write; `apply_event_terms` (the `events`
    row first, then the counter row); the `event_changes` row; `events.event.changed`; a hide
    when a new match appears on a published event; the response view; one commit.
    """

    def __init__(
        self,
        repository: EventLifecycleRepository,
        readers: EventViewReaders,
        screening: TextScreeningService,
        media: MediaAttachmentService,
        terms: ParticipationTermsService,
        outbox: EventOutbox,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._repository = repository
        self._readers = readers
        self._screening = screening
        self._media = media
        self._terms = terms
        self._outbox = outbox
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, organizer_id: UUID, event_id: UUID, command: UpdateEventCommand, language: str
    ) -> EventUpdateResult:
        now = self._clock()
        event = await load_authored_event(event_id, organizer_id, repository=self._repository)
        if event.state not in EDITABLE_STATES:
            raise EventNotEditableError
        if now >= event.start_at:
            raise EventAlreadyStartedError
        photos = tuple(await self._repository.list_photos(event.id))
        edit = await apply_event_edit(
            event,
            command,
            photos,
            now=now,
            location=await self._resolve_location(event, command, language),
        )
        await self._check_against_joined(event, edit)
        hide = await self._screen(edit)
        if edit.photos is not None and "photos" in edit.changed_fields:
            await replace_event_photos(
                event.id,
                organizer_id,
                edit.photos,
                photos,
                media=self._media,
                repository=self._repository,
                session=self._session,
            )
        if edit.changed_fields:
            await self._repository.write_event_content(edit.event)
        audience = await self._apply_terms(event, edit, now)
        await self._record_change(event, edit, audience, now)
        stored = edit.event
        outcome = UpdateOutcome.SAVED
        if hide is not None:
            stored = await transition_event(
                edit.event,
                hide,
                TransitionActor(kind=ActorKind.ORGANIZER, actor_id=organizer_id),
                now=now,
                repository=self._repository,
                terms=self._terms,
                outbox=self._outbox,
                session=self._session,
            )
            outcome = UpdateOutcome.HIDDEN_PENDING_REVIEW
        view = await build_event_organizer_view(
            stored,
            language=language,
            now=now,
            repository=self._repository,
            readers=self._readers,
        )
        await self._unit_of_work.commit()
        return EventUpdateResult(
            event=view,
            outcome=outcome,
            participants_notified=edit.schedule_or_place_changed
            and event.state is EventState.PUBLISHED,
            warnings=view.warnings,
        )

    async def _resolve_location(
        self, event: Event, command: UpdateEventCommand, language: str
    ) -> ResolvedLocation | None:
        """The catalog checks of create, run when the location, category or city was sent."""
        if (
            isinstance(command.location, Unset)
            and isinstance(command.category_id, Unset)
            and isinstance(command.city_id, Unset)
        ):
            return None
        current = (
            EventLocationChoice(event.location_place_id, None, None)
            if event.location_place_id is not None
            else EventLocationChoice(None, event.location_address, event.location_point)
        )
        return await resolve_event_location(
            category_id=pick(command.category_id, event.category_id),
            city_id=pick(command.city_id, event.city_id),
            location=pick(command.location, current),
            language=language,
            catalogs=self._readers.catalogs,
            places=self._readers.places,
        )

    async def _check_against_joined(self, event: Event, edit: EditedEvent) -> None:
        capacity_changed = "capacity" in edit.changed_fields
        restriction_changed = "restriction" in edit.changed_fields
        if not (capacity_changed or restriction_changed):
            return
        joined_count = await self._readers.membership.count_joined(event.id)
        if capacity_changed and not capacity_fits_joined(edit.event.capacity, joined_count):
            raise EventCapacityBelowParticipantsError(joined_count=joined_count)
        if (
            restriction_changed
            and joined_count > 0
            and restriction_is_tightened(event.restriction, edit.event.restriction)
        ):
            raise EventRestrictionAfterJoinError

    async def _screen(self, edit: EditedEvent) -> HideTransition | None:
        """A clear match refuses; a new match on a published event hides it (BRQ-04 A16)."""
        if not edit.screened_texts_changed:
            return None
        screened = await screen_event_text(
            title=edit.event.title,
            description=edit.event.description,
            photo_captions=[(photo.media_id, photo.alt_text) for photo in edit.new_photo_captions],
            screening=self._screening,
        )
        if screened.verdict is not ScreeningVerdict.AMBIGUOUS:
            return None
        if edit.event.state is not EventState.PUBLISHED:
            return None
        return HideTransition(
            reason_kind="stop_word_match",
            reason=translate("event_hidden_pending_review"),
            matched_stop_word_ids=tuple(match.stop_word_id for match in screened.matches),
        )

    async def _apply_terms(
        self, before: Event, edit: EditedEvent, now: datetime
    ) -> EventAudienceSnapshot:
        """Capacity, times and the material-change time reach participations only here (AD-3)."""
        if before.state is not EventState.PUBLISHED or not edit.changed_fields:
            return _NO_AUDIENCE
        try:
            return await self._terms.apply_event_terms(
                self._session,
                before.id,
                before.organizer_id,
                edit.event.capacity,
                edit.event.start_at,
                edit.event.end_at,
                now if edit.schedule_or_place_changed else None,
            )
        except CapacityBelowParticipantsError as error:
            joined_count = await self._readers.membership.count_joined(before.id)
            raise EventCapacityBelowParticipantsError(joined_count=joined_count) from error

    async def _record_change(
        self, before: Event, edit: EditedEvent, audience: EventAudienceSnapshot, now: datetime
    ) -> None:
        if not edit.changed_fields or before.state not in {
            EventState.PUBLISHED,
            EventState.UNDER_REVIEW,
        }:
            return
        if before.state is EventState.PUBLISHED and edit.schedule_or_place_changed:
            near_start = is_near_start(before.start_at, now)
            await self._repository.insert_change(
                EventChange(
                    id=uuid4(),
                    event_id=before.id,
                    changed_fields=tuple(
                        field for field in _CHANGE_FIELDS if field in edit.changed_fields
                    ),
                    old_values=_schedule_values(before),
                    changed_at=now,
                    within_two_hours_of_start=near_start,
                    confirmed_count_at_change=await self._readers.membership.count_confirmations(
                        before.id
                    ),
                    left_after_change_count=0,
                    counted_as_cancellation=False,
                )
            )
        await self._outbox.emit(
            event_changed_event(
                edit.event,
                changed_fields=edit.changed_fields,
                old=_payload_values(before),
                new=_payload_values(edit.event),
                schedule_or_place_changed=edit.schedule_or_place_changed,
                capacity_old=before.capacity,
                joined_user_ids=audience.joined_user_ids,
                waitlisted_user_ids=audience.waitlisted_user_ids,
                changed_at=now,
            )
        )


def _payload_values(event: Event) -> dict[str, object]:
    return {
        "start_at": event.start_at,
        "end_at": event.end_at,
        "location_text": event.location_address,
        "meeting_point_text": None if event.meeting_point is None else event.meeting_point.address,
    }


def _schedule_values(event: Event) -> dict[str, object]:
    meeting = event.meeting_point
    return {
        "start_at": event.start_at.isoformat(),
        "end_at": event.end_at.isoformat(),
        "location": {
            "place_id": None if event.location_place_id is None else str(event.location_place_id),
            "address": event.location_address,
            "lat": event.location_point.latitude,
            "lng": event.location_point.longitude,
        },
        "meeting_point": None
        if meeting is None
        else {
            "address": meeting.address,
            "lat": meeting.point.latitude,
            "lng": meeting.point.longitude,
            "note": meeting.note,
        },
    }
