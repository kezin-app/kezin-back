"""Target titles the server itself wrote into snapshots, in the request language (BRQ-13 S1;
reports.md §2.4). Snapshots store the English form; names and event titles typed by users are
left as they are."""

from app.common.localization.service import translate
from app.modules.reports.domain.enums import TargetType

# The words the target readers of users, events, chats and invitations store as titles.
PHOTO_PREFIX = "Photo of "
_PHOTO_TARGETS = frozenset({TargetType.AVATAR, TargetType.COVER_PHOTO, TargetType.PHOTO})
_FIXED_TITLES: dict[TargetType, tuple[str, str]] = {
    TargetType.EVENT: ("Event", "report_target_event_title"),
    TargetType.MESSAGE: ("Chat message", "report_target_message_title"),
    TargetType.INVITATION: ("Invitation", "report_target_invitation_title"),
}


def localized_target_title(target_type: TargetType, title: str) -> str:
    if target_type in _PHOTO_TARGETS and title.startswith(PHOTO_PREFIX):
        return translate("report_target_photo_title").format(name=title.removeprefix(PHOTO_PREFIX))
    fixed = _FIXED_TITLES.get(target_type)
    if fixed is not None and title == fixed[0]:
        return translate(fixed[1])
    return title
