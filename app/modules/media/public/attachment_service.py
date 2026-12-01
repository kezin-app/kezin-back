"""`MediaAttachmentService` over the media tables (`_ports.md`; AD-3; BRQ-02 S9; BRQ-04 R7;
BRQ-11 R9, R10, 4.7).

Writing port: every method works on the caller's `AsyncSession` and never commits or opens a second
session, so an attachment or a release is atomic with the owner's own write and a rollback drops
it. Lock order: the caller's entity row first, then the media rows in ascending id order.
Raises `MediaNotFound`, `MediaNotReady`, `MediaPurposeMismatch`, `MediaAlreadyClaimed` (attach).
Emits nothing; file purges after a release are media's own jobs.
"""

from collections.abc import Callable, Collection, Mapping, Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.media import MediaImageValue, MediaPurpose
from app.modules.media.application.use_cases.attach_media import AttachMediaUseCase
from app.modules.media.application.use_cases.release_media import ReleaseMediaUseCase
from app.modules.media.application.use_cases.retain_media import RetainMediaUseCase
from app.modules.media.domain.interfaces.integrations import ImageUrlSigner
from app.modules.media.domain.interfaces.repositories import MediaAttachmentRepository


class MediaAttachmentService:
    def __init__(
        self,
        *,
        repository_for: Callable[[AsyncSession], MediaAttachmentRepository],
        signer: ImageUrlSigner,
        cdn_base_url: str,
        clock: Clock = utc_now,
    ) -> None:
        self._repository_for = repository_for
        self._signer = signer
        self._cdn_base_url = cdn_base_url
        self._clock = clock

    async def attach(
        self,
        session: AsyncSession,
        owner_id: UUID,
        media_ids: Sequence[UUID],
        purpose: MediaPurpose,
        owner_module: str,
        ref_id: UUID | None = None,
    ) -> Mapping[UUID, MediaImageValue]:
        use_case = AttachMediaUseCase(
            self._repository_for(session), self._signer, self._cdn_base_url, self._clock
        )
        return await use_case.execute(owner_id, media_ids, purpose, owner_module, ref_id)

    async def release(
        self,
        session: AsyncSession,
        media_ids: Sequence[UUID],
        owner_module: str,
        ref_id: UUID | None = None,
    ) -> None:
        await ReleaseMediaUseCase(self._repository_for(session), self._clock).execute(
            media_ids, owner_module, ref_id
        )

    async def retain(
        self,
        session: AsyncSession,
        media_ids: Collection[UUID],
        until: datetime,
        reason: str,
    ) -> None:
        await RetainMediaUseCase(self._repository_for(session)).execute(media_ids, until, reason)
