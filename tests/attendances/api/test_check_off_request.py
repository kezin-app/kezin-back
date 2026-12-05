"""`AttendanceCheckOffRequest` (attendances.yaml): unique ids per list, no id in both lists, at
most 500 per list, `confirm_qr_removal` false by default, no unknown field."""

from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.modules.attendances.api.schemas import AttendanceCheckOffRequest


def test_a_valid_request_becomes_the_command() -> None:
    mark, unmark = uuid4(), uuid4()

    command = AttendanceCheckOffRequest.model_validate(
        {"mark_user_ids": [str(mark)], "unmark_user_ids": [str(unmark)]}
    ).to_command()

    assert (command.mark_user_ids, command.unmark_user_ids, command.confirm_qr_removal) == (
        (mark,),
        (unmark,),
        False,
    )


@pytest.mark.parametrize(
    "body",
    [
        {"mark_user_ids": ["same"], "unmark_user_ids": ["same"]},
        {"mark_user_ids": ["same", "same"], "unmark_user_ids": []},
        {"mark_user_ids": [], "unmark_user_ids": ["same", "same"]},
        {"mark_user_ids": []},
        {"mark_user_ids": [], "unmark_user_ids": [], "location": "43.2,76.9"},
        {"mark_user_ids": ["not-a-uuid"], "unmark_user_ids": []},
    ],
)
def test_invalid_requests_are_refused(body: dict[str, object]) -> None:
    same = str(uuid4())
    payload = {
        key: [same if item == "same" else item for item in value]
        if isinstance(value, list)
        else value
        for key, value in body.items()
    }

    with pytest.raises(ValidationError):
        AttendanceCheckOffRequest.model_validate(payload)


def test_a_list_holds_at_most_500_ids() -> None:
    AttendanceCheckOffRequest.model_validate(
        {"mark_user_ids": [str(uuid4()) for _ in range(500)], "unmark_user_ids": []}
    )
    with pytest.raises(ValidationError):
        AttendanceCheckOffRequest.model_validate(
            {"mark_user_ids": [str(uuid4()) for _ in range(501)], "unmark_user_ids": []}
        )
