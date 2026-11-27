import asyncio
import logging
from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.catalogs import CatalogReader
from app.common.contracts.identity import (
    IdentityAlreadyBound,
    PendingIdentity,
    RegistrationIdentityService,
    RegistrationTokenInvalid,
)
from app.common.contracts.legal_documents import LegalDocumentVersionReader
from app.common.contracts.sessions import SessionService
from app.common.contracts.text_screening import (
    ScreenedText,
    ScreeningVerdict,
    TextScreeningService,
)
from app.common.events.outbox import EventOutbox
from app.common.exceptions.base import ApplicationError
from app.modules.users.application.dto import RegisteredUserDto, RegisterUserCommand
from app.modules.users.domain.entities import (
    DocumentVersion,
    IdentityFlag,
    NewAppUser,
    NewConsentRecord,
    NewIdentityFlag,
)
from app.modules.users.domain.enums import ConsentMethod, ConsentType, IdentityFlagReason
from app.modules.users.domain.events import (
    age_review_queued_event,
    consent_changed_event,
    user_registered_event,
)
from app.modules.users.domain.exceptions import (
    CatalogItemInvalidError,
    ConsentRequiredError,
    DisplayNameNotAllowedError,
    DocumentVersionNotCurrentError,
    IdentityAlreadyRegisteredError,
    InvalidDisplayNameError,
    RegistrationBlockedError,
    RegistrationRequestInvalidError,
    RegistrationTokenInvalidError,
    UnderMinimumAgeError,
)
from app.modules.users.domain.interfaces.repositories import (
    IdentityFlagRepository,
    RegistrationRepository,
    UnitOfWork,
)
from app.modules.users.domain.rules.age import IDENTITY_FLAG_DURATION, is_of_minimum_age
from app.modules.users.domain.rules.display_name import normalize_display_name
from app.modules.users.domain.rules.registration_documents import (
    DocumentSetProblem,
    RegistrationDocuments,
    document_set_problem,
    split_registration_documents,
)

logger = logging.getLogger(__name__)

_DISPLAY_NAME_FIELD = "display_name"


class RegisterUserUseCase:
    """`users_register_user` (users.yaml; BRQ-01 S5, A13, A14, A16, R9-R11; users-design.md
    §Registration order).

    Every check that needs only the request runs before the registration token is redeemed, so
    a form error leaves the token usable: the consent documents (VALIDATION_FAILED,
    CONSENT_REQUIRED, DOCUMENT_VERSION_NOT_CURRENT), the display name (INVALID_DISPLAY_NAME,
    DISPLAY_NAME_NOT_ALLOWED) and the city and interests (CATALOG_ITEM_INVALID).

    Then the token is redeemed (REGISTRATION_TOKEN_INVALID). An identity with an active flag is
    refused with REGISTRATION_BLOCKED; a retry with another date of birth also queues an age
    review and emits `users.age_review.queued`, unless that date already has an open review
    under the flag. A person under 18 on the Asia/Almaty date is
    flagged for 30 days and refused with UNDER_MINIMUM_AGE. These refusals commit their rows
    and create no account; the token stays spent.

    Otherwise one transaction inserts the users row and the C1 (and C5) consent records, binds
    the identity, issues the first session and emits `users.user.registered` and one
    `users.consent.changed` per record. An identity bound meanwhile rolls everything back
    (IDENTITY_ALREADY_REGISTERED). The date of birth, the token, the identity hash and the
    phone are never logged.
    """

    def __init__(
        self,
        registrations: RegistrationRepository,
        flags: IdentityFlagRepository,
        identities: RegistrationIdentityService,
        sessions: SessionService,
        catalogs: CatalogReader,
        legal_documents: LegalDocumentVersionReader,
        screening: TextScreeningService,
        outbox: EventOutbox,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        *,
        clock: Clock = utc_now,
    ) -> None:
        self._registrations = registrations
        self._flags = flags
        self._identities = identities
        self._sessions = sessions
        self._catalogs = catalogs
        self._legal_documents = legal_documents
        self._screening = screening
        self._outbox = outbox
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(self, command: RegisterUserCommand) -> RegisteredUserDto:
        documents = await self._consent_documents(command)
        display_name = await self._display_name(command.display_name)
        await self._require_catalog_items(command)

        identity = await self._redeem_token(command.registration_token)
        now = self._clock()
        await self._refuse_flagged_identity(identity, command, now)
        await self._refuse_minor(identity, command, now)
        return await self._create_account(identity, command, documents, display_name, now)

    async def _consent_documents(self, command: RegisterUserCommand) -> RegistrationDocuments:
        problem = document_set_problem(command.documents, c5_granted=command.c5_granted)
        if problem is DocumentSetProblem.MALFORMED:
            raise RegistrationRequestInvalidError()
        if problem is DocumentSetProblem.MISSING:
            raise ConsentRequiredError()
        documents = split_registration_documents(command.documents, c5_granted=command.c5_granted)
        if not await self._all_current(documents.all):
            raise DocumentVersionNotCurrentError()
        return documents

    async def _all_current(self, documents: Sequence[DocumentVersion]) -> bool:
        for document in documents:
            if not await self._legal_documents.is_current(document.document_type, document.version):
                return False
        return True

    async def _display_name(self, raw: str) -> str:
        name = normalize_display_name(raw)
        if name is None:
            raise InvalidDisplayNameError()
        result = await self._screening.screen([ScreenedText(field=_DISPLAY_NAME_FIELD, text=name)])
        if result.verdict is not ScreeningVerdict.PASS:
            raise DisplayNameNotAllowedError(rule_reference=result.rule_code)
        return name

    async def _require_catalog_items(self, command: RegisterUserCommand) -> None:
        cities = await self._catalogs.get_cities([command.city_id], command.language)
        city = cities.get(command.city_id)
        if city is None or not city.is_active:
            raise CatalogItemInvalidError(field_name="city_id")
        if not command.interest_ids:
            return
        categories = await self._catalogs.get_categories(
            list(command.interest_ids), command.language
        )
        if any(
            (category := categories.get(interest_id)) is None or not category.is_active
            for interest_id in command.interest_ids
        ):
            raise CatalogItemInvalidError(field_name="interest_ids")

    async def _redeem_token(self, token: str) -> PendingIdentity:
        try:
            return await self._identities.consume_registration_token(self._session, token)
        except RegistrationTokenInvalid as exc:
            raise RegistrationTokenInvalidError() from exc

    async def _refuse_flagged_identity(
        self, identity: PendingIdentity, command: RegisterUserCommand, now: datetime
    ) -> None:
        flag = await self._flags.get_active_flag(identity.identity_hash, now)
        if flag is None:
            return
        if _is_retry_with_another_date(flag, command) and not await self._flags.has_open_age_review(
            flag.id, command.date_of_birth
        ):
            try:
                await self._queue_age_review(flag, command, now)
                await self._unit_of_work.commit()
            except BaseException:
                await self._rollback_quietly()
                raise
        error = RegistrationBlockedError(retry_at=flag.flagged_until)
        _log_refusal(error, identity)
        raise error

    async def _queue_age_review(
        self, flag: IdentityFlag, command: RegisterUserCommand, now: datetime
    ) -> None:
        review = await self._flags.insert_age_review(flag, command.date_of_birth, now)
        await self._outbox.emit(age_review_queued_event(review))

    async def _refuse_minor(
        self, identity: PendingIdentity, command: RegisterUserCommand, now: datetime
    ) -> None:
        if is_of_minimum_age(command.date_of_birth, now):
            return
        flag = NewIdentityFlag(
            identity_hash=identity.identity_hash,
            reason=IdentityFlagReason.UNDER_AGE_REGISTRATION,
            flagged_until=now + IDENTITY_FLAG_DURATION,
            first_date_of_birth=command.date_of_birth,
        )
        try:
            await self._flags.insert_flag(flag, now)
            await self._unit_of_work.commit()
        except BaseException:
            await self._rollback_quietly()
            raise
        error = UnderMinimumAgeError()
        _log_refusal(error, identity)
        raise error

    async def _create_account(
        self,
        identity: PendingIdentity,
        command: RegisterUserCommand,
        documents: RegistrationDocuments,
        display_name: str,
        now: datetime,
    ) -> RegisteredUserDto:
        try:
            result = await self._write_account(identity, command, documents, display_name, now)
            await self._unit_of_work.commit()
        except IdentityAlreadyBound as exc:
            await self._rollback_quietly()
            error = IdentityAlreadyRegisteredError()
            _log_refusal(error, identity)
            raise error from exc
        except BaseException as exc:
            if not isinstance(exc, (ApplicationError, asyncio.CancelledError)):
                logger.error(
                    "registration_failed provider=%s error=%s",
                    identity.provider,
                    type(exc).__name__,
                )
            await self._rollback_quietly()
            raise
        logger.info(
            "user_registered user_id=%s provider=%s c5_granted=%s",
            result.user_id,
            identity.provider,
            command.c5_granted,
        )
        return result

    async def _write_account(
        self,
        identity: PendingIdentity,
        command: RegisterUserCommand,
        documents: RegistrationDocuments,
        display_name: str,
        now: datetime,
    ) -> RegisteredUserDto:
        user_id = await self._registrations.insert_app_user(
            NewAppUser(
                display_name=display_name,
                date_of_birth=command.date_of_birth,
                city_id=command.city_id,
                interest_ids=command.interest_ids,
                effective_language=command.language,
            ),
            now,
        )
        await self._record_consent(user_id, ConsentType.C1, documents.c1, now)
        if documents.c5 is not None:
            await self._record_consent(user_id, ConsentType.C5, documents.c5, now)
        await self._identities.bind_identity(self._session, user_id, identity)
        tokens = await self._sessions.issue_session(self._session, user_id, command.device)
        await self._outbox.emit(
            user_registered_event(
                user_id=user_id, registered_at=now, platform=command.device.platform
            )
        )
        return RegisteredUserDto(user_id=user_id, tokens=tokens)

    async def _record_consent(
        self,
        user_id: UUID,
        consent_type: ConsentType,
        documents: tuple[DocumentVersion, ...],
        now: datetime,
    ) -> None:
        record = await self._registrations.insert_consent_record(
            user_id,
            NewConsentRecord(
                consent_type=consent_type,
                granted=True,
                documents=documents,
                method=ConsentMethod.REGISTRATION,
            ),
            now,
        )
        await self._outbox.emit(consent_changed_event(record))

    async def _rollback_quietly(self) -> None:
        """Roll back without letting a rollback failure hide the original error."""
        try:
            await self._unit_of_work.rollback()
        except BaseException:
            logger.error("registration_rollback_failed", exc_info=True)


def _is_retry_with_another_date(flag: IdentityFlag, command: RegisterUserCommand) -> bool:
    """A refused date is kept on the flag; a flag without one (a suspected minor) has no date
    to compare, so no review is queued."""
    return (
        flag.first_date_of_birth is not None and flag.first_date_of_birth != command.date_of_birth
    )


def _log_refusal(error: ApplicationError, identity: PendingIdentity) -> None:
    logger.warning("registration_refused reason=%s provider=%s", error.code, identity.provider)
