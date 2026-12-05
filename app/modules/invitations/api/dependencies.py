from typing import Annotated

from fastapi import Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.accounts import AccountReader
from app.common.contracts.blocks import BlockReader
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.contracts.people import PersonReader
from app.common.events.outbox import EventOutbox
from app.common.pagination.schemas import BaseListRequest, SortingMethod, build_base_list_request
from app.core.config import get_settings
from app.core.database import SqlAlchemyUnitOfWork, get_db
from app.core.dependencies import (
    get_account_reader,
    get_block_reader,
    get_event_membership_reader,
    get_event_outbox,
    get_event_reader,
    get_person_reader,
)
from app.modules.invitations.application.use_cases.create_private_link import (
    CreatePrivateLinkUseCase,
)
from app.modules.invitations.application.use_cases.decline_invitation import (
    DeclineInvitationUseCase,
)
from app.modules.invitations.application.use_cases.get_invitation_quota import (
    GetInvitationQuotaUseCase,
)
from app.modules.invitations.application.use_cases.get_private_link import GetPrivateLinkUseCase
from app.modules.invitations.application.use_cases.get_share_payload import (
    GetSharePayloadUseCase,
)
from app.modules.invitations.application.use_cases.list_received_invitations import (
    ListReceivedInvitationsUseCase,
)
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
from app.modules.invitations.application.use_cases.search_invitation_candidates import (
    SearchInvitationCandidatesUseCase,
)
from app.modules.invitations.application.use_cases.send_invitations import (
    SendInvitationsUseCase,
)
from app.modules.invitations.application.use_cases.update_private_link import (
    UpdatePrivateLinkUseCase,
)
from app.modules.invitations.domain.interfaces.integrations import PrivateLinkTokenCodec
from app.modules.invitations.infrastructure.integrations.hmac_link_token_codec import (
    HmacLinkTokenCodec,
)
from app.modules.invitations.infrastructure.persistence.sqlalchemy_invitation_repository import (
    SqlAlchemyInvitationCooldownRepository,
    SqlAlchemyInvitationRepository,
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


def get_invitation_repository(
    session: AsyncSession = Depends(get_db),
) -> SqlAlchemyInvitationRepository:
    return SqlAlchemyInvitationRepository(session)


def get_share_payload_use_case(
    events: EventReader = Depends(get_event_reader),
    membership: EventMembershipReader = Depends(get_event_membership_reader),
    links: SqlAlchemyPrivateLinkRepository = Depends(get_private_link_repository),
    codec: PrivateLinkTokenCodec = Depends(get_private_link_token_codec),
) -> GetSharePayloadUseCase:
    return GetSharePayloadUseCase(events, membership, links, codec)


def search_invitation_candidates_use_case(
    events: EventReader = Depends(get_event_reader),
    membership: EventMembershipReader = Depends(get_event_membership_reader),
    people: PersonReader = Depends(get_person_reader),
    invitations: SqlAlchemyInvitationRepository = Depends(get_invitation_repository),
) -> SearchInvitationCandidatesUseCase:
    return SearchInvitationCandidatesUseCase(events, membership, people, invitations)


def candidate_list_params(
    page_number: Annotated[int, Query(ge=1)] = 1,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    sorting_method: Annotated[SortingMethod, Query()] = SortingMethod.ASC,
    sort_key: Annotated[
        str,
        Query(min_length=1, description="Column to sort by. Invalid -> INVALID_SORT_KEY (422)."),
    ] = "display_name",
) -> BaseListRequest:
    return build_base_list_request(
        page_number=page_number, limit=limit, sorting_method=sorting_method, sort_key=sort_key
    )


def get_cooldown_repository(
    session: AsyncSession = Depends(get_db),
) -> SqlAlchemyInvitationCooldownRepository:
    return SqlAlchemyInvitationCooldownRepository(session)


def send_invitations_use_case(
    events: EventReader = Depends(get_event_reader),
    membership: EventMembershipReader = Depends(get_event_membership_reader),
    people: PersonReader = Depends(get_person_reader),
    accounts: AccountReader = Depends(get_account_reader),
    blocks: BlockReader = Depends(get_block_reader),
    invitations: SqlAlchemyInvitationRepository = Depends(get_invitation_repository),
    cooldowns: SqlAlchemyInvitationCooldownRepository = Depends(get_cooldown_repository),
    outbox: EventOutbox = Depends(get_event_outbox),
    unit_of_work: SqlAlchemyUnitOfWork = Depends(get_unit_of_work),
) -> SendInvitationsUseCase:
    return SendInvitationsUseCase(
        events,
        membership,
        people,
        accounts,
        blocks,
        invitations,
        cooldowns,
        outbox,
        unit_of_work,
    )


def get_invitation_quota_use_case(
    invitations: SqlAlchemyInvitationRepository = Depends(get_invitation_repository),
    cooldowns: SqlAlchemyInvitationCooldownRepository = Depends(get_cooldown_repository),
) -> GetInvitationQuotaUseCase:
    return GetInvitationQuotaUseCase(invitations, cooldowns)


SendInvitationsUseCaseDep = Annotated[SendInvitationsUseCase, Depends(send_invitations_use_case)]
GetInvitationQuotaUseCaseDep = Annotated[
    GetInvitationQuotaUseCase, Depends(get_invitation_quota_use_case)
]


def list_received_invitations_use_case(
    invitations: SqlAlchemyInvitationRepository = Depends(get_invitation_repository),
    events: EventReader = Depends(get_event_reader),
    people: PersonReader = Depends(get_person_reader),
) -> ListReceivedInvitationsUseCase:
    return ListReceivedInvitationsUseCase(invitations, events, people)


def decline_invitation_use_case(
    invitations: SqlAlchemyInvitationRepository = Depends(get_invitation_repository),
    unit_of_work: SqlAlchemyUnitOfWork = Depends(get_unit_of_work),
) -> DeclineInvitationUseCase:
    return DeclineInvitationUseCase(invitations, unit_of_work)


def received_list_params(
    page_number: Annotated[int, Query(ge=1)] = 1,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    sorting_method: Annotated[SortingMethod, Query()] = SortingMethod.DESC,
    sort_key: Annotated[
        str,
        Query(min_length=1, description="Column to sort by. Invalid -> INVALID_SORT_KEY (422)."),
    ] = "created_at",
) -> BaseListRequest:
    return build_base_list_request(
        page_number=page_number, limit=limit, sorting_method=sorting_method, sort_key=sort_key
    )


ReceivedListDep = Annotated[BaseListRequest, Depends(received_list_params)]
ListReceivedInvitationsUseCaseDep = Annotated[
    ListReceivedInvitationsUseCase, Depends(list_received_invitations_use_case)
]
DeclineInvitationUseCaseDep = Annotated[
    DeclineInvitationUseCase, Depends(decline_invitation_use_case)
]
CandidateListDep = Annotated[BaseListRequest, Depends(candidate_list_params)]
GetSharePayloadUseCaseDep = Annotated[GetSharePayloadUseCase, Depends(get_share_payload_use_case)]
SearchInvitationCandidatesUseCaseDep = Annotated[
    SearchInvitationCandidatesUseCase, Depends(search_invitation_candidates_use_case)
]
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
