from sqlalchemy.ext.asyncio import AsyncSession

from app.common.authorization.restriction import SessionScope
from app.common.contracts.accounts import AccountSummary
from app.common.contracts.consents import ConsentStatusReader
from app.common.contracts.sessions import SessionDevice, SessionService
from app.modules.auth.application.dto import SessionTokensDto, SignedInDto
from app.modules.auth.application.mappers.account_mapper import account_restriction_for


async def sign_in_account(
    consent_reader: ConsentStatusReader,
    session_service: SessionService,
    session: AsyncSession,
    *,
    summary: AccountSummary,
    device: SessionDevice,
) -> SignedInDto:
    """Opens an app session for an account that exists and is not `deleted` (SMS, Apple /
    Google and the account link of BRQ-01 A12): `SessionService.issue_session` (scope from the
    status, ACCOUNT_DELETION_PENDING for a deletion-pending account, `auth.session.created`),
    `consent_required` and `account_restriction`. The caller commits."""
    issued = await session_service.issue_session(session, summary.user_id, device)
    consent_required = await consent_reader.has_pending_consents(summary.user_id)
    return SignedInDto(
        user_id=summary.user_id,
        tokens=SessionTokensDto(
            access_token=issued.access_token,
            refresh_token=issued.refresh_token,
            access_expires_at=issued.access_expires_at,
            refresh_expires_at=issued.refresh_expires_at,
        ),
        consent_required=consent_required,
        session_scope=SessionScope(issued.session_scope),
        account_restriction=account_restriction_for(summary),
    )
