from uuid import UUID

from app.common.authorization.restriction import SessionScope
from app.common.contracts.accounts import AccountSummary
from app.modules.auth.domain.interfaces.integrations import (
    AccessTokenPayload,
    AccessTokenSigner,
    SignedAccessToken,
)


def sign_access_token(
    tokens: AccessTokenSigner,
    *,
    summary: AccountSummary,
    session_id: UUID,
    kind: str,
    scope: SessionScope,
) -> SignedAccessToken:
    return tokens.create_access_token(
        AccessTokenPayload(
            user_id=summary.user_id,
            session_id=session_id,
            kind=kind,
            role=summary.role,
            scope=scope.value,
            authorization_version=summary.authorization_version,
        )
    )
