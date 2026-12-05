from uuid import UUID

from app.common.clock import Clock, utc_now
from app.modules.requests.application.dto import (
    ActionDto,
    RefsDto,
    RequestDetailDto,
    TimelineEntryDto,
)
from app.modules.requests.application.mappers.request_mapper import (
    localized_reason,
    request_item_dto,
)
from app.modules.requests.domain.enums import RequestType
from app.modules.requests.domain.exceptions import RequestNotFoundError
from app.modules.requests.domain.interfaces.repositories import RequestRepository
from app.modules.requests.domain.rules.request_actions import allowed_actions


class GetRequestUseCase:
    """`requests_get_request` (BRQ-02 S8.4, A18, R13, AC14, AC15; BRQ-05 S2.3, AC15; BRQ-11 S2.2,
    S2.3, S4.2, A8; BRQ-10 A10, AC11, AC12).

    Owner only: another user's or a purged id is REQUEST_NOT_FOUND. `reply_outcome` is returned for
    report rows only (the sole outcome a reporter sees about another user's sanction). R1:
    `refs.participation_id` is always null; the join-request cancel action carries `refs.event_id`.
    One clock read.
    """

    def __init__(self, requests: RequestRepository, clock: Clock = utc_now) -> None:
        self._requests = requests
        self._clock = clock

    async def execute(self, user_id: UUID, request_id: UUID) -> RequestDetailDto:
        row = await self._requests.get_for_user(request_id, user_id)
        if row is None:
            raise RequestNotFoundError
        timeline = await self._requests.list_timeline(row.id)
        now = self._clock()
        return RequestDetailDto(
            item=request_item_dto(row),
            timeline=tuple(
                TimelineEntryDto(
                    entry.status_detail, entry.occurred_at, localized_reason(entry.note_code)
                )
                for entry in timeline
            ),
            reason=localized_reason(row.reason_code),
            reply_outcome=(
                row.reply_outcome.value
                if row.reply_outcome is not None and row.type is RequestType.REPORT
                else None
            ),
            actions=tuple(
                ActionDto(action.kind.value, action.available_until)
                for action in allowed_actions(row, now)
            ),
            refs=RefsDto(
                event_id=row.subject_event_id,
                participation_id=None,
                export_id=row.export_id,
                case_id=row.case_id,
                decision_id=row.decision_id,
            ),
        )
