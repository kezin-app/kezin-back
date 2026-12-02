from app.common.localization.service import translate
from app.modules.requests.application.dto import RequestItemDto, SubjectDto
from app.modules.requests.domain.entities import Request
from app.modules.requests.domain.enums import SubjectKind


def subject_dto(request: Request) -> SubjectDto:
    """Event title as written, the localized "Account", or the case number (BRQ-02 S8.2; R3)."""
    if request.subject_kind is SubjectKind.EVENT:
        label = request.subject_event_title or translate("request_subject_event")
    elif request.subject_kind is SubjectKind.ACCOUNT:
        label = translate("request_subject_account")
    else:
        label = request.case_number or translate("request_subject_case")
    return SubjectDto(
        kind=request.subject_kind,
        label=label,
        event_id=request.subject_event_id,
        case_number=request.case_number,
    )


def request_item_dto(request: Request) -> RequestItemDto:
    return RequestItemDto(
        request_id=request.id,
        type=request.type,
        status=request.status,
        status_detail=request.status_detail,
        subject=subject_dto(request),
        created_at=request.created_at,
        updated_at=request.updated_at,
        deadline_at=request.deadline_at,
    )
