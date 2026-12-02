from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.blocks import BlockReader
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.contracts.people import PersonReader
from app.core.config import get_settings
from app.core.database import SqlAlchemyUnitOfWork, get_db
from app.core.dependencies import (
    get_block_reader,
    get_event_membership_reader,
    get_event_reader,
    get_person_reader,
)
from app.modules.invitations.application.use_cases.create_private_link import (
    CreatePrivateLinkUseCase,
)
from app.modules.invitations.application.use_cases.get_private_link import GetPrivateLinkUseCase
from app.modules.invitations.application.use_cases.preview_private_link import (
    PreviewPrivateLinkUseCase,
)
from app.modules.invitations.application.use_cases.redeem_private_link import (
    RedeemPrivateLinkUseCase,
)
from app.modules.invitations.application.use_cases.regenerate_private_link import (
    RegeneratePrivateLinkUseCase,
)
from app.modules.invitations.application.use_cases.revoke_private_link import (
    RevokePrivateLinkUseCase,
)
from app.modules.invitations.application.use_cases.update_private_link import (
    UpdatePrivateLinkUseCase,
)
from app.modules.invitations.domain.interfaces.integrations import PrivateLinkTokenCodec
from app.modules.invitations.infrastructure.integrations.hmac_link_token_codec import (
    HmacLinkTokenCodec,
)
from app.modules.invitations.infrastructure.persistence.sqlalchemy_private_link_repository import (
    SqlAlchemyPrivateLinkRepository,
)


def get_private_link_token_codec() -> PrivateLinkTokenCodec:
    return HmacLinkTokenCodec(get_settings().private_link_hmac_key)


def get_private_link_repository(
    session: AsyncSession = Depends(get_db),
) -> SqlAlchemyPrivateLinkRepository:
    return SqlAlchemyPrivateLinkRepository(session)


def get_unit_of_work(session: AsyncSession = Depends(get_db)) -> SqlAlchemyUnitOfWork:
    return SqlAlchemyUnitOfWork(session)


def get_private_link_use_case(
    events: EventReader = Depends(get_event_reader),
    links: SqlAlchemyPrivateLinkRepository = Depends(get_private_link_repository),
    codec: PrivateLinkTokenCodec = Depends(get_private_link_token_codec),
    unit_of_work: SqlAlchemyUnitOfWork = Depends(get_unit_of_work),
) -> GetPrivateLinkUseCase:
    return GetPrivateLinkUseCase(events, links, codec, unit_of_work)


def create_private_link_use_case(
    events: EventReader = Depends(get_event_reader),
    links: SqlAlchemyPrivateLinkRepository = Depends(get_private_link_repository),
    codec: PrivateLinkTokenCodec = Depends(get_private_link_token_codec),
    unit_of_work: SqlAlchemyUnitOfWork = Depends(get_unit_of_work),
) -> CreatePrivateLinkUseCase:
    return CreatePrivateLinkUseCase(events, links, codec, unit_of_work)


def update_private_link_use_case(
    events: EventReader = Depends(get_event_reader),
    links: SqlAlchemyPrivateLinkRepository = Depends(get_private_link_repository),
    codec: PrivateLinkTokenCodec = Depends(get_private_link_token_codec),
    unit_of_work: SqlAlchemyUnitOfWork = Depends(get_unit_of_work),
) -> UpdatePrivateLinkUseCase:
    return UpdatePrivateLinkUseCase(events, links, codec, unit_of_work)


def revoke_private_link_use_case(
    events: EventReader = Depends(get_event_reader),
    links: SqlAlchemyPrivateLinkRepository = Depends(get_private_link_repository),
    unit_of_work: SqlAlchemyUnitOfWork = Depends(get_unit_of_work),
) -> RevokePrivateLinkUseCase:
    return RevokePrivateLinkUseCase(events, links, unit_of_work)


def regenerate_private_link_use_case(
    events: EventReader = Depends(get_event_reader),
    links: SqlAlchemyPrivateLinkRepository = Depends(get_private_link_repository),
    codec: PrivateLinkTokenCodec = Depends(get_private_link_token_codec),
    unit_of_work: SqlAlchemyUnitOfWork = Depends(get_unit_of_work),
) -> RegeneratePrivateLinkUseCase:
    return RegeneratePrivateLinkUseCase(events, links, codec, unit_of_work)


def preview_private_link_use_case(
    events: EventReader = Depends(get_event_reader),
    people: PersonReader = Depends(get_person_reader),
    links: SqlAlchemyPrivateLinkRepository = Depends(get_private_link_repository),
    codec: PrivateLinkTokenCodec = Depends(get_private_link_token_codec),
    unit_of_work: SqlAlchemyUnitOfWork = Depends(get_unit_of_work),
) -> PreviewPrivateLinkUseCase:
    return PreviewPrivateLinkUseCase(events, people, links, codec, unit_of_work)


def redeem_private_link_use_case(
    events: EventReader = Depends(get_event_reader),
    membership: EventMembershipReader = Depends(get_event_membership_reader),
    blocks: BlockReader = Depends(get_block_reader),
    links: SqlAlchemyPrivateLinkRepository = Depends(get_private_link_repository),
    codec: PrivateLinkTokenCodec = Depends(get_private_link_token_codec),
    unit_of_work: SqlAlchemyUnitOfWork = Depends(get_unit_of_work),
) -> RedeemPrivateLinkUseCase:
    return RedeemPrivateLinkUseCase(events, membership, blocks, links, codec, unit_of_work)


PreviewPrivateLinkUseCaseDep = Annotated[
    PreviewPrivateLinkUseCase, Depends(preview_private_link_use_case)
]
RedeemPrivateLinkUseCaseDep = Annotated[
    RedeemPrivateLinkUseCase, Depends(redeem_private_link_use_case)
]
GetPrivateLinkUseCaseDep = Annotated[GetPrivateLinkUseCase, Depends(get_private_link_use_case)]
CreatePrivateLinkUseCaseDep = Annotated[
    CreatePrivateLinkUseCase, Depends(create_private_link_use_case)
]
UpdatePrivateLinkUseCaseDep = Annotated[
    UpdatePrivateLinkUseCase, Depends(update_private_link_use_case)
]
RevokePrivateLinkUseCaseDep = Annotated[
    RevokePrivateLinkUseCase, Depends(revoke_private_link_use_case)
]
RegeneratePrivateLinkUseCaseDep = Annotated[
    RegeneratePrivateLinkUseCase, Depends(regenerate_private_link_use_case)
]
