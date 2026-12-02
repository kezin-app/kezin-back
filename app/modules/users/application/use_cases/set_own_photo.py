from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.automated_decisions import AutomatedDecisionReader
from app.common.contracts.media import (
    MediaAttachmentService,
    MediaNotFound,
    MediaNotReady,
    MediaPurposeMismatch,
)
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
from app.modules.users.domain.exceptions import (
    AppAccountMissingError,
    PhotoMediaNotFoundError,
    PhotoMediaNotReadyError,
    PhotoMediaPurposeMismatchError,
)
from app.modules.users.domain.interfaces.repositories import AccountRepository, UnitOfWork
from app.modules.users.domain.rules.profile_photos import (
    MEDIA_OWNER_MODULE,
    current_photo_id,
    with_photo,
)


class SetOwnPhotoUseCase:
    """`users_set_avatar` and `users_set_cover` (users.yaml; BRQ-02 S9.1-S9.3, S9.5, A14, A19,
    A21, R12, R14, AC12, AC16-AC18).

    Order (lock order of `_ports.md`): lock the users row, attach the new media object through
    `MediaAttachmentService` (owner, purpose, ready, visible), release the previous one, write the
    column, compose the own profile, commit. Everything is one transaction on the request's
    session, so on any failure (MEDIA_NOT_FOUND 404, MEDIA_NOT_READY 409, MEDIA_PURPOSE_MISMATCH
    422, a failing read port 503) the previous photo stays and nothing is half-saved (A14). The
    previous object is only released; the media orphan job keeps it for "Undo" for 24 hours.
    Setting the photo that is already set changes nothing. "Undo" is the same call with the
    previous media id.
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

    async def execute(self, user_id: UUID, media_id: UUID, language: str) -> OwnProfileDto:
        try:
            own = await self._apply(user_id, media_id, language)
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        return own

    async def _apply(self, user_id: UUID, media_id: UUID, language: str) -> OwnProfileDto:
        profile = await self._accounts.lock_profile(user_id)
        if profile is None or profile.display_name is None:
            raise AppAccountMissingError()
        previous = current_photo_id(profile, self._photo)
        try:
            await self._media.attach(
                self._session,
                user_id,
                [media_id],
                self._photo.value,
                MEDIA_OWNER_MODULE,
                user_id,
            )
        except MediaNotFound as error:
            raise PhotoMediaNotFoundError() from error
        except MediaNotReady as error:
            raise PhotoMediaNotReadyError() from error
        except MediaPurposeMismatch as error:
            raise PhotoMediaPurposeMismatchError() from error
        if previous is not None and previous != media_id:
            await self._media.release(self._session, [previous], MEDIA_OWNER_MODULE, user_id)
        now = self._clock()
        await self._accounts.set_photo(user_id, self._photo, media_id, now)
        updated = with_photo(profile, self._photo, media_id)
        facts = await load_profile_facts(updated, language, self._sources)
        reliability = await load_own_reliability(
            user_id, language, self._reliabilities, self._decisions
        )
        return own_profile(updated, facts, reliability, now)
