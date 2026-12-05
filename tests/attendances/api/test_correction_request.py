"""`AdminAttendanceCorrectionRequest` (attendances.admin.yaml): the reason is checked by the use
case, so a missing or short one reaches it (ATTENDANCE_CORRECTION_REASON_REQUIRED, D-ATT-32);
unknown fields and actions are refused."""

from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.modules.attendances.api.schemas import AdminAttendanceCorrectionRequest
from app.modules.attendances.domain.enums import CorrectionAction


def test_a_full_request_becomes_the_command() -> None:
    user_id, case_id = uuid4(), uuid4()

    command = AdminAttendanceCorrectionRequest.model_validate(
        {"action": "add", "user_id": str(user_id), "reason": "Seen", "case_id": str(case_id)}
    ).to_command()

    assert (command.action, command.user_id, command.reason, command.case_id) == (
        CorrectionAction.ADD,
        user_id,
        "Seen",
        case_id,
    )


def test_a_missing_reason_and_case_reach_the_use_case() -> None:
    command = AdminAttendanceCorrectionRequest.model_validate(
        {"action": "remove", "user_id": str(uuid4())}
    ).to_command()

    assert (command.action, command.reason, command.case_id) == (
        CorrectionAction.REMOVE,
        None,
        None,
    )


@pytest.mark.parametrize(
    "body",
    [
        {"action": "merge", "user_id": "00000000-0000-0000-0000-000000000001"},
        {"action": "add", "user_id": "not-a-uuid"},
        {"action": "add", "user_id": "00000000-0000-0000-0000-000000000001", "method": "qr"},
    ],
)
def test_an_unknown_action_bad_id_or_extra_field_is_refused(body: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        AdminAttendanceCorrectionRequest.model_validate(body)
