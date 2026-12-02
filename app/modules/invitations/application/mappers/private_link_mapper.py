from datetime import datetime

from app.modules.invitations.application.dto import PrivateLinkDto
from app.modules.invitations.domain.entities import PrivateLink
from app.modules.invitations.domain.rules.link_limits import valid_until
from app.modules.invitations.domain.rules.share_links import private_link_url


def private_link_dto(link: PrivateLink, *, token: str, event_start_at: datetime) -> PrivateLinkDto:
    return PrivateLinkDto(
        private_link_id=link.id,
        url=private_link_url(token),
        status=link.status,
        expires_at=link.expires_at,
        max_uses=link.max_uses,
        uses_count=link.uses_count,
        valid_until=valid_until(expires_at=link.expires_at, event_start_at=event_start_at),
        created_at=link.created_at,
    )
