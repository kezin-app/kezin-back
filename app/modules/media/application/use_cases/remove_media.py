from app.modules.media.application.dto import RemoveMedia
from app.modules.media.domain.enums import MediaVisibility
from app.modules.media.domain.interfaces.repositories import MediaObjectRepository


class RemoveMediaUseCase:
    """`reports.moderation_action.finalized` on an image (BRQ-11 R10; BRQ-13 A18).

    The appeal window closed or the decision was confirmed: a hidden object that the finalized
    action hid becomes `removed`. `retain_until` is kept; the file is deleted by the purge job
    after it. Any other state or action id changes nothing.
    """

    def __init__(self, repository: MediaObjectRepository) -> None:
        self._repository = repository

    async def execute(self, command: RemoveMedia) -> bool:
        record = await self._repository.get_for_update(command.media_id)
        if (
            record is None
            or record.visibility is not MediaVisibility.HIDDEN
            or record.hidden_by_action_id != command.action_id
        ):
            return False
        await self._repository.mark_removed(command.media_id)
        return True
