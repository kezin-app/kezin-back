from app.modules.auth.domain.interfaces.integrations import LinkTokenGenerator
from app.modules.auth.infrastructure.integrations._opaque_token_generator import (
    OpaqueTokenGenerator,
)


class OpaqueLinkTokenGenerator(OpaqueTokenGenerator, LinkTokenGenerator):
    """Account-link tokens of BRQ-01 A12 (`auth:link:{token_hash}`)."""
