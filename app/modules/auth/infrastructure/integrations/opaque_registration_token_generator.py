from app.modules.auth.domain.interfaces.integrations import RegistrationTokenGenerator
from app.modules.auth.infrastructure.integrations._opaque_token_generator import (
    OpaqueTokenGenerator,
)


class OpaqueRegistrationTokenGenerator(OpaqueTokenGenerator, RegistrationTokenGenerator):
    """Registration tokens (`auth:registration:{token_hash}`)."""
