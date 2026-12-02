"""Status of a request from its `status_detail`, and the forward-only moves (requests.md §3;
BRQ-02 4.6; BRQ-05 R15, A5; BRQ-11 4.6; Q-REQUESTS-2)."""

from app.modules.requests.domain.enums import RequestStatus, RequestType, StatusDetail

D = StatusDetail
S = RequestStatus

_STATUS: dict[RequestType, dict[StatusDetail, RequestStatus]] = {
    RequestType.JOIN_REQUEST: {
        D.PENDING: S.UNDER_REVIEW,
        D.APPROVED_WAITLISTED: S.UNDER_REVIEW,
        D.APPROVED: S.APPROVED,
        D.DECLINED: S.REJECTED,
        D.EXPIRED: S.REJECTED,
        D.CANCELLED: S.CANCELLED,
    },
    RequestType.APPEAL: {
        D.UNDER_REVIEW: S.UNDER_REVIEW,
        D.UPHELD: S.APPROVED,
        D.REJECTED: S.REJECTED,
        D.RESOLVED: S.DONE,
    },
    RequestType.REPORT: {
        D.RECEIVED: S.UNDER_REVIEW,
        D.IN_REVIEW: S.UNDER_REVIEW,
        D.ANSWERED: S.DONE,
        D.APPEALED: S.DONE,
        D.CLOSED: S.DONE,
    },
    RequestType.EXPORT: {D.PREPARING: S.UNDER_REVIEW, D.READY: S.DONE, D.EXPIRED: S.DONE},
    RequestType.MODERATION_DECISION: {
        D.APPLIED: S.DONE,
        D.APPEALED: S.DONE,
        D.UPHELD: S.DONE,
        D.LIFTED: S.DONE,
    },
}

# Moves a row may make; a state absent here is terminal. `done` rows move within done.
_MOVES: dict[RequestType, dict[StatusDetail, frozenset[StatusDetail]]] = {
    RequestType.JOIN_REQUEST: {
        D.PENDING: frozenset(
            {D.APPROVED, D.APPROVED_WAITLISTED, D.DECLINED, D.EXPIRED, D.CANCELLED}
        ),
        D.APPROVED_WAITLISTED: frozenset({D.APPROVED, D.EXPIRED, D.CANCELLED}),
    },
    RequestType.APPEAL: {D.UNDER_REVIEW: frozenset({D.UPHELD, D.REJECTED, D.RESOLVED})},
    RequestType.REPORT: {
        D.RECEIVED: frozenset({D.IN_REVIEW, D.ANSWERED, D.APPEALED, D.CLOSED}),
        D.IN_REVIEW: frozenset({D.ANSWERED, D.APPEALED, D.CLOSED}),
        D.ANSWERED: frozenset({D.APPEALED, D.CLOSED}),
        D.APPEALED: frozenset({D.ANSWERED, D.CLOSED}),
    },
    RequestType.EXPORT: {
        D.PREPARING: frozenset({D.READY, D.EXPIRED}),
        D.READY: frozenset({D.EXPIRED}),
    },
    RequestType.MODERATION_DECISION: {
        D.APPLIED: frozenset({D.APPEALED, D.UPHELD, D.LIFTED}),
        D.APPEALED: frozenset({D.UPHELD, D.LIFTED}),
    },
}


def status_for(request_type: RequestType, detail: StatusDetail) -> RequestStatus | None:
    """None when the detail does not belong to the type."""
    return _STATUS[request_type].get(detail)


def may_move(request_type: RequestType, current: StatusDetail, new: StatusDetail) -> bool:
    """Forward only: `approved`, `declined`, `expired`, `cancelled` and the like never go back to
    `under_review`; `approved_waitlisted` moves only to approved, expired or cancelled."""
    return new in _MOVES[request_type].get(current, frozenset())
