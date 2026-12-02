from app.common.clock import Clock, utc_now
from app.modules.media.application.dto import EraseUserMedia
from app.modules.media.application.operations.discard_media_files_operation import (
    discard_media_files,
)
from app.modules.media.domain.interfaces.integrations import MediaFileStorage
from app.modules.media.domain.interfaces.repositories import (
    MediaAttachmentRepository,
    MediaObjectRepository,
)
from app.modules.media.domain.rules.legal_holds import is_retained

USERS_MODULE = "users"


class EraseUserMediaUseCase:
    """`users.user.deleted` v2 (BRQ-02 S5.3, A8; AD-4; adversary F9).

    Locks every object of the erased user in ascending id order and releases the attachments of
    module users (avatar and cover). Then, per object: one listed in `held_scopes` of module
    media (or every object when a scope lists no ids) keeps its file and gets the hold marker;
    one with a retention in the future keeps its file; one that another module still attaches is
    left to that module (events handles its own erasure); every other object is discarded now.
    Repeating the event changes nothing.
    """

    def __init__(
        self,
        objects: MediaObjectRepository,
        attachments: MediaAttachmentRepository,
        files: MediaFileStorage,
        clock: Clock = utc_now,
    ) -> None:
        self._objects = objects
        self._attachments = attachments
        self._files = files
        self._clock = clock

    async def execute(self, command: EraseUserMedia) -> int:
        now = self._clock()
        records = await self._objects.lock_owned(command.user_id)
        await self._attachments.release_module([r.id for r in records], USERS_MODULE, now)
        discarded = 0
        for record in records:
            if record.file_deleted_at is not None:
                continue
            if command.held_all or record.id in command.held_ids:
                await self._objects.hold([record.id])
                continue
            if is_retained(record.retain_until, now):
                continue
            if await self._attachments.has_active_attachment(record.id):
                continue
            await discard_media_files(self._objects, self._files, record, now)
            discarded += 1
        return discarded
