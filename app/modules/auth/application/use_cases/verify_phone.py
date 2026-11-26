import asyncio
import logging
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import AccountReader, AccountSummary
from app.common.contracts.people import PersonReader, PersonRefValue
from app.common.events.outbox import EventOutbox
from app.common.exceptions.base import ApplicationError, InvalidDependencyStateError
from app.modules.auth.application.dto import (
    PhoneLinkRequiredDto,
    PhoneVerificationResultDto,
    PhoneVerifiedDto,
)
from app.modules.auth.application.mappers.otp_record_mapper import verified_record
from app.modules.auth.domain.enums import AuthIdentityProvider
from app.modules.auth.domain.events import phone_verified_event
from app.modules.auth.domain.exceptions import PhoneAlreadyVerifiedError
from app.modules.auth.domain.interfaces.integrations import LinkTokenGenerator, OtpCodeHasher
from app.modules.auth.domain.interfaces.repositories import AuthRepository, UnitOfWork
from app.modules.auth.domain.interfaces.stores import AccountLinkStore, OtpStore
from app.modules.auth.domain.rules.account_link import PendingAccountLink
from app.modules.auth.domain.rules.otp import OtpPurpose, phone_tail

logger = logging.getLogger(__name__)

_PHONE = AuthIdentityProvider.PHONE
# A bind that loses a race is retried once after a stale owner is released.
_BIND_ATTEMPTS = 2
# `PersonRef.display_name` of components/common.yaml.
_DISPLAY_NAME_LENGTH = range(1, 41)


def _presentable(person: PersonRefValue) -> bool:
    """A deleted person is shown as the localized "Deleted user"; any other needs a display
    name the contract accepts (1-40 characters)."""
    return person.is_deleted or len(person.display_name) in _DISPLAY_NAME_LENGTH


class VerifyPhoneUseCase:
    """`auth_verify_phone` (auth.yaml; BRQ-01 S4.3, A8, A9, A12, R5, R6, AC8).

    An account that already has a phone is refused with PHONE_ALREADY_VERIFIED before the code
    is looked at. The code follows the sign-in rules (`OtpStore.attempt_code`: constant time,
    3 attempts, 5 minutes, single use, consumed in Redis before PostgreSQL is written), and the
    record must be a `verify_phone` code issued to the caller: a sign-in code or another user's
    code is OTP_REQUEST_NOT_FOUND and keeps its attempts.

    A free phone (or the stale identity of a deleted or missing account, deleted in the same
    transaction) is bound to the caller and `auth.phone.verified` is emitted. A phone of
    another account A changes nothing: a 10-minute single-use link token is stored in Redis as
    a hash (`auth:link:{token_hash}`) and A's `PersonRef` is returned (never its phone or
    e-mail), so the client asks for confirmation.
    """

    def __init__(
        self,
        otp_store: OtpStore,
        code_hasher: OtpCodeHasher,
        auth_repository: AuthRepository,
        account_reader: AccountReader,
        person_reader: PersonReader,
        outbox: EventOutbox,
        link_store: AccountLinkStore,
        link_tokens: LinkTokenGenerator,
        unit_of_work: UnitOfWork,
        *,
        clock: Clock = utc_now,
    ) -> None:
        self._otp = otp_store
        self._hasher = code_hasher
        self._auth = auth_repository
        self._accounts = account_reader
        self._people = person_reader
        self._outbox = outbox
        self._links = link_store
        self._link_tokens = link_tokens
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, user_id: UUID, otp_request_id: UUID, code: str
    ) -> PhoneVerificationResultDto:
        if await self._auth.get_phone(user_id) is not None:
            raise PhoneAlreadyVerifiedError()
        now = self._clock()
        decision = await self._otp.attempt_code(
            otp_request_id,
            purpose=OtpPurpose.VERIFY_PHONE,
            code_matches=lambda code_hash: self._hasher.matches(code, code_hash),
            now=now,
            owner=user_id,
        )
        phone = verified_record(decision, otp_request_id).phone
        try:
            result = await self._attach_or_link(user_id, phone)
            await self._unit_of_work.commit()
        except BaseException as exc:
            if not isinstance(exc, (ApplicationError, asyncio.CancelledError)):
                # The code is spent already (auth.md §2.5); the client requests a new one.
                logger.error(
                    "phone_verification_failed user_id=%s otp_request_id=%s phone=%s error=%s",
                    user_id,
                    otp_request_id,
                    phone_tail(phone),
                    type(exc).__name__,
                )
            await self._rollback_quietly(user_id)
            raise
        if isinstance(result, PhoneVerifiedDto):
            logger.info("phone_verified user_id=%s phone=%s", user_id, phone_tail(phone))
        else:
            logger.info(
                "phone_link_confirmation_required user_id=%s existing_user_id=%s phone=%s",
                user_id,
                result.existing_account.user_id,
                phone_tail(phone),
            )
        return result

    async def _attach_or_link(self, user_id: UUID, phone: str) -> PhoneVerificationResultDto:
        # Serializes with a concurrent link of the caller, which closes this account.
        await self._auth.lock_identity_changes(user_id)
        for _ in range(_BIND_ATTEMPTS):
            owner = await self._live_owner(phone)
            if owner is not None:
                return await self._link_required(user_id, owner, phone)
            verified_at = self._clock()
            if await self._auth.bind_phone_identity(
                user_id=user_id, phone=phone, verified_at=verified_at
            ):
                await self._outbox.emit(
                    phone_verified_event(user_id=user_id, verified_at=verified_at)
                )
                return PhoneVerifiedDto(phone_verified_at=verified_at)
            # A concurrent request won: either the caller got a phone, or the phone an owner
            # (which the next pass links to, or releases when it is stale and binds again).
            if await self._auth.get_phone(user_id) is not None:
                raise PhoneAlreadyVerifiedError()
        raise InvalidDependencyStateError("postgres")

    async def _live_owner(self, phone: str) -> AccountSummary | None:
        """The account the phone belongs to; the identity of a deleted or missing account is
        stale (auth.md §2.1) and is deleted in this transaction."""
        owner_id = await self._auth.find_identity_user_id(_PHONE, phone)
        if owner_id is None:
            return None
        summary = await self._accounts.get_account_summary(owner_id)
        if summary is None or summary.status == "deleted":
            await self._auth.delete_identity(_PHONE, phone)
            return None
        return summary

    async def _link_required(
        self, user_id: UUID, owner: AccountSummary, phone: str
    ) -> PhoneLinkRequiredDto:
        if owner.user_id == user_id:
            raise PhoneAlreadyVerifiedError()
        person = (await self._people.get_person_refs([owner.user_id])).get(owner.user_id)
        if person is None or not _presentable(person):
            # AccountReader found the account in this request; PersonReader must give a reference
            # the response can carry, checked before anything is stored or committed.
            raise InvalidDependencyStateError("users")
        issued_at = self._clock()
        link = PendingAccountLink(
            from_user_id=user_id, to_user_id=owner.user_id, phone=phone, issued_at=issued_at
        )
        token = self._link_tokens.generate()
        await self._links.save(self._link_tokens.hash(token), link, now=issued_at)
        return PhoneLinkRequiredDto(
            link_token=token, link_expires_at=link.expires_at, existing_account=person
        )

    async def _rollback_quietly(self, user_id: UUID) -> None:
        """Roll back without letting a rollback failure hide the original error."""
        try:
            await self._unit_of_work.rollback()
        except BaseException:
            logger.error("phone_verification_rollback_failed user_id=%s", user_id, exc_info=True)
