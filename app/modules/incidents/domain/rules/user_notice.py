"""What a user notice must carry before it is sent (`incidents.admin.yaml`
`admin_incidents_notify_users`; `incidents.md` §8; BRQ-13 S5 step 3, AC11; BRQ-14 S1.3).

Pure: every recipient reads the notice in their own language, so the ru, kk and en texts are all
required and a blank one (empty or only whitespace) counts as missing. A `listed_users` notice
needs at least one user. Both refusals are `INCIDENT_NOTICE_TEXT_MISSING`.
"""

from collections.abc import Sequence
from uuid import UUID

from app.modules.incidents.domain.entities import NoticeTexts
from app.modules.incidents.domain.enums import NoticeAudience
from app.modules.incidents.domain.exceptions import IncidentNoticeTextMissingError


def require_notice_content(
    audience: NoticeAudience, user_ids: Sequence[UUID], texts: NoticeTexts
) -> None:
    """Raises `IncidentNoticeTextMissingError`."""
    if any(not text.strip() for text in (texts.ru, texts.kk, texts.en)):
        raise IncidentNoticeTextMissingError()
    if audience is NoticeAudience.LISTED_USERS and not user_ids:
        raise IncidentNoticeTextMissingError()
