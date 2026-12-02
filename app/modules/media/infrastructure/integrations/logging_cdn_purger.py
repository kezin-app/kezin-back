import logging

from app.modules.media.domain.interfaces.integrations import CdnPurger

logger = logging.getLogger(__name__)


class LoggingCdnPurger(CdnPurger):
    """The CDN purge adapter of the local stack: there is no CDN, the public prefix of the store
    is the delivery, so a delete of the object is the purge. It only records the request. A real
    CDN and its purge API are a deploy concern behind this Protocol (media SPEC, Q-E8-1)."""

    async def purge(self, object_key: str) -> None:
        logger.info("media_cdn_purge_requested")
