from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.automated_decisions import AutomatedDecisionReader
from app.common.contracts.media import MediaAttachmentService
from app.common.contracts.reliability import ReliabilityReader
from app.modules.users.application.dto import OwnProfileDto, ProfileSources
from app.modules.users.application.mappers.profile_mapper import own_profile
from app.modules.users.application.operations.load_own_reliability_operation import (
    load_own_reliability,
)
from app.modules.users.application.operations.load_profile_facts_operation import (
    load_profile_facts,
)
from app.modules.users.domain.enums import ProfilePhoto
from app.modules.users.domain.exceptions import AppAccountMissingError
from app.modules.users.domain.interfaces.repositories import AccountRepository, UnitOfWork
from app.modules.users.domain.rules.profile_photos import (
    MEDIA_OWNER_MODULE,
    current_photo_id,
    with_photo,
)


class RemoveOwnPhotoUseCase:
    """`users_remove_avatar` and `users_remove_cover` (users.yaml; BRQ-02 S9.5, A15, A21, AC18).

    Removes without confirmation: lock the users row, release the attachment, clear the column,
    compose the own profile, commit, all on the request's session. The media object is not
    deleted; the media orphan job purges it 24 hours later, so "Undo" (the set operation with
    the previous media id) works meanwhile. Removing when nothing is set returns the profile
    unchanged.
    """

    def __init__(
        self,
        accounts: AccountRepository,
        media: MediaAttachmentService,
        session: AsyncSession,
        sources: ProfileSources,
        reliabilities: ReliabilityReader,
        decisions: AutomatedDecisionReader,
        unit_of_work: UnitOfWork,
        photo: ProfilePhoto,
        clock: Clock = utc_now,
    ) -> None:
        self._accounts = accounts
        self._media = media
        self._session = session
        self._sources = sources
        self._reliabilities = reliabilities
        self._decisions = decisions
        self._unit_of_work = unit_of_work
        self._photo = photo
        self._clock = clock

    async def execute(self, user_id: UUID, language: str) -> OwnProfileDto:
        try:
            own = await self._apply(user_id, language)
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        return own

    async def _apply(self, user_id: UUID, language: str) -> OwnProfileDto:
        profile = await self._accounts.lock_profile(user_id)
        if profile is None or profile.display_name is None:
            raise AppAccountMissingError()
        now = self._clock()
        previous = current_photo_id(profile, self._photo)
        updated = profile
        if previous is not None:
            await self._media.release(self._session, [previous], MEDIA_OWNER_MODULE, user_id)
            await self._accounts.set_photo(user_id, self._photo, None, now)
            updated = with_photo(profile, self._photo, None)
        facts = await load_profile_facts(updated, language, self._sources)
        reliability = await load_own_reliability(
            user_id, language, self._reliabilities, self._decisions
        )
        return own_profile(updated, facts, reliability, now)
