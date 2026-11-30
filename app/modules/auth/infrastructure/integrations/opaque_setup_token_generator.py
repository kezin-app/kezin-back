from app.modules.auth.domain.interfaces.integrations import SetupTokenGenerator
from app.modules.auth.infrastructure.integrations._opaque_token_generator import (
    OpaqueTokenGenerator,
)


class OpaqueSetupTokenGenerator(OpaqueTokenGenerator, SetupTokenGenerator):
    """Staff setup tokens (BRQ-13 4.3): 32 random bytes, URL-safe; `auth_staff_credentials` keeps
    only the SHA-256 hex."""
