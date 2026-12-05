"""Actions offered on a request (requests.md §3; BRQ-02 S8.4). Pure: each is a call into the
owning module, made by the client with the ids in `refs`."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from app.modules.requests.domain.entities import Request
from app.modules.requests.domain.enums import RequestType, StatusDetail


class ActionKind(StrEnum):
    CANCEL_JOIN_REQUEST = "cancel_join_request"
    DOWNLOAD_EXPORT = "download_export"
    OPEN_REPLY = "open_reply"
    APPEAL = "appeal"


@dataclass(frozen=True, slots=True)
class Action:
    kind: ActionKind
    available_until: datetime | None


_REPLY_DETAILS = {
    RequestType.REPORT: frozenset(
        {StatusDetail.ANSWERED, StatusDetail.APPEALED, StatusDetail.CLOSED}
    ),
    RequestType.APPEAL: frozenset(
        {StatusDetail.UPHELD, StatusDetail.REJECTED, StatusDetail.RESOLVED}
    ),
}


def allowed_actions(request: Request, now: datetime) -> tuple[Action, ...]:
    """`cancel_join_request` while pending or approved_waitlisted; `download_export` while ready
    and the link is valid; `open_reply` when a report or appeal is answered; `appeal` while
    `appeal_until` is in the future on an answered report or an applied moderation decision."""
    actions: list[Action] = []
    detail = request.status_detail
    if request.type is RequestType.JOIN_REQUEST and detail in (
        StatusDetail.PENDING,
        StatusDetail.APPROVED_WAITLISTED,
    ):
        actions.append(Action(ActionKind.CANCEL_JOIN_REQUEST, None))
    if (
        request.type is RequestType.EXPORT
        and detail is StatusDetail.READY
        and request.link_expires_at is not None
        and request.link_expires_at > now
    ):
        actions.append(Action(ActionKind.DOWNLOAD_EXPORT, request.link_expires_at))
    if detail in _REPLY_DETAILS.get(request.type, frozenset()):
        actions.append(Action(ActionKind.OPEN_REPLY, None))
    appealable = (request.type is RequestType.REPORT and detail is StatusDetail.ANSWERED) or (
        request.type is RequestType.MODERATION_DECISION and detail is StatusDetail.APPLIED
    )
    if appealable and request.appeal_until is not None and request.appeal_until > now:
        actions.append(Action(ActionKind.APPEAL, request.appeal_until))
    return tuple(actions)
