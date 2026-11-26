"""`VerifyPhoneUseCase` with in-memory doubles (story 2-7).

The stack-level matrix is in
`tests/auth/integration/test_phone_verification_api_integration.py`.
"""

from collections.abc import Callable
from datetime import datetime
from uuid import UUID, uuid4

import pytest

from app.common.contracts.people import PersonRefValue
from app.common.exceptions.base import InvalidDependencyStateError
from app.modules.auth.application.dto import PhoneLinkRequiredDto, PhoneVerifiedDto
from app.modules.auth.domain.exceptions import OtpRequestNotFoundError, PhoneAlreadyVerifiedError
from app.modules.auth.domain.rules.account_link import LINK_TOKEN_TTL, PendingAccountLink
from app.modules.auth.domain.rules.otp import OtpPurpose, OtpRecord
from tests.auth.fakes import InMemoryAuthRepository, account
from tests.auth.phone_verification_harness import CODE, NOW, PHONE, Harness, person, run_async


class ScriptedBindRepository(InMemoryAuthRepository):
    """`bind_phone_identity` answers False while `races` has entries; each entry is what the
    winning concurrent transaction did first."""

    def __init__(self) -> None:
        super().__init__()
        self.races: list[Callable[[], None]] = []
        self.binds = 0

    async def bind_phone_identity(
        self, *, user_id: UUID, phone: str, verified_at: datetime
    ) -> bool:
        self.binds += 1
        if self.races:
            self.races.pop(0)()
            return False
        return await super().bind_phone_identity(
            user_id=user_id, phone=phone, verified_at=verified_at
        )


@run_async
async def test_a_free_phone_is_bound_to_the_caller_and_emits_phone_verified() -> None:
    harness = Harness()
    record = harness.otp.add(purpose=OtpPurpose.VERIFY_PHONE, user_id=harness.caller)

    result = await harness.verify().execute(harness.caller, record.otp_request_id, CODE)

    assert result == PhoneVerifiedDto(phone_verified_at=NOW)
    assert harness.repository.identities[("phone", PHONE)][0] == harness.caller
    (event,) = harness.outbox.events
    assert event.name == "auth.phone.verified"
    assert event.payload == {"user_id": harness.caller, "verified_at": NOW}
    assert harness.unit_of_work.commits == 1


@run_async
async def test_a_phone_of_a_deleted_account_is_stale_and_is_bound_to_the_caller() -> None:
    deleted = uuid4()
    harness = Harness(account(deleted, status="deleted"))
    harness.bind(deleted, "phone", PHONE)
    record = harness.otp.add(purpose=OtpPurpose.VERIFY_PHONE, user_id=harness.caller)

    result = await harness.verify().execute(harness.caller, record.otp_request_id, CODE)

    assert isinstance(result, PhoneVerifiedDto)
    assert harness.repository.identities[("phone", PHONE)][0] == harness.caller


@run_async
async def test_an_owned_phone_returns_a_link_token_and_changes_nothing() -> None:
    harness = Harness()
    harness.accounts.accounts[harness.owner] = account(harness.owner)
    harness.bind(harness.owner, "phone", PHONE)
    record = harness.otp.add(purpose=OtpPurpose.VERIFY_PHONE, user_id=harness.caller)

    result = await harness.verify().execute(harness.caller, record.otp_request_id, CODE)

    assert isinstance(result, PhoneLinkRequiredDto)
    assert result.existing_account == person(harness.owner)
    assert result.link_expires_at == NOW + LINK_TOKEN_TTL
    assert harness.links.saved == {
        harness.tokens.hash(result.link_token): PendingAccountLink(
            from_user_id=harness.caller, to_user_id=harness.owner, phone=PHONE, issued_at=NOW
        )
    }
    assert harness.repository.identities[("phone", PHONE)][0] == harness.owner
    assert harness.outbox.events == []


@run_async
async def test_a_sign_in_code_or_another_users_code_is_not_found_and_keeps_its_attempts() -> None:
    harness = Harness()
    sign_in = harness.otp.add(purpose=OtpPurpose.SIGN_IN, user_id=None)
    foreign = harness.otp.add(purpose=OtpPurpose.VERIFY_PHONE, user_id=uuid4())

    for record in (sign_in, foreign):
        with pytest.raises(OtpRequestNotFoundError):
            await harness.verify().execute(harness.caller, record.otp_request_id, CODE)
        assert harness.otp.records[record.otp_request_id] == record


@run_async
async def test_verify_on_an_account_with_a_phone_is_refused_before_the_code_is_spent() -> None:
    harness = Harness()
    harness.bind(harness.caller, "phone", "+77010000099")
    record = harness.otp.add(purpose=OtpPurpose.VERIFY_PHONE, user_id=harness.caller)

    with pytest.raises(PhoneAlreadyVerifiedError):
        await harness.verify().execute(harness.caller, record.otp_request_id, CODE)

    assert record.otp_request_id in harness.otp.records


@pytest.mark.parametrize("name", [None, "", "x" * 41])
@run_async
async def test_an_owner_without_a_presentable_person_reference_is_503_before_anything_is_stored(
    name: str | None,
) -> None:
    harness = Harness()
    harness.accounts.accounts[harness.owner] = account(harness.owner)
    harness.bind(harness.owner, "phone", PHONE)
    harness.people.people = {} if name is None else {harness.owner: person(harness.owner, name)}
    record = harness.otp.add(purpose=OtpPurpose.VERIFY_PHONE, user_id=harness.caller)

    with pytest.raises(InvalidDependencyStateError):
        await harness.verify().execute(harness.caller, record.otp_request_id, CODE)

    assert harness.links.saved == {}
    assert (harness.unit_of_work.commits, harness.unit_of_work.rollbacks) == (0, 1)


@run_async
async def test_a_deleted_owner_reference_needs_no_display_name() -> None:
    harness = Harness()
    harness.accounts.accounts[harness.owner] = account(harness.owner, status="deletion_requested")
    harness.bind(harness.owner, "phone", PHONE)
    harness.people.people[harness.owner] = PersonRefValue(
        user_id=harness.owner, display_name="", avatar=None, is_deleted=True, is_commercial=False
    )
    record = harness.otp.add(purpose=OtpPurpose.VERIFY_PHONE, user_id=harness.caller)

    result = await harness.verify().execute(harness.caller, record.otp_request_id, CODE)

    assert isinstance(result, PhoneLinkRequiredDto)


def _racing_harness() -> tuple[Harness, ScriptedBindRepository, OtpRecord]:
    repository = ScriptedBindRepository()
    harness = Harness(repository=repository)
    record = harness.otp.add(purpose=OtpPurpose.VERIFY_PHONE, user_id=harness.caller)
    return harness, repository, record


@run_async
async def test_a_lost_bind_because_the_caller_got_a_phone_is_phone_already_verified() -> None:
    harness, repository, record = _racing_harness()
    repository.races.append(lambda: harness.bind(harness.caller, "phone", "+77010000099"))

    with pytest.raises(PhoneAlreadyVerifiedError):
        await harness.verify().execute(harness.caller, record.otp_request_id, CODE)

    assert repository.binds == 1


@run_async
async def test_a_lost_bind_to_a_live_owner_needs_link_confirmation() -> None:
    harness, repository, record = _racing_harness()
    harness.accounts.accounts[harness.owner] = account(harness.owner)
    repository.races.append(lambda: harness.bind(harness.owner, "phone", PHONE))

    result = await harness.verify().execute(harness.caller, record.otp_request_id, CODE)

    assert isinstance(result, PhoneLinkRequiredDto)
    assert result.existing_account.user_id == harness.owner


@run_async
async def test_a_lost_bind_to_a_stale_owner_is_retried_once_and_binds() -> None:
    harness, repository, record = _racing_harness()
    stale = uuid4()
    harness.accounts.accounts[stale] = account(stale, status="deleted")
    repository.races.append(lambda: harness.bind(stale, "phone", PHONE))

    result = await harness.verify().execute(harness.caller, record.otp_request_id, CODE)

    assert isinstance(result, PhoneVerifiedDto)
    assert repository.binds == 2
    assert harness.repository.identities[("phone", PHONE)][0] == harness.caller


@run_async
async def test_a_bind_that_fails_again_after_the_retry_is_dependency_unavailable() -> None:
    harness, repository, record = _racing_harness()
    repository.races.extend([lambda: None, lambda: None])

    with pytest.raises(InvalidDependencyStateError):
        await harness.verify().execute(harness.caller, record.otp_request_id, CODE)

    assert repository.binds == 2
    assert harness.outbox.events == []
