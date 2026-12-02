from collections.abc import Collection, Mapping
from uuid import UUID

from app.common.contracts.people import PersonReader, PersonRefValue
from app.modules.audits.application.dto import AuditActorDto


async def load_people(
    people: PersonReader, actor_ids: Collection[UUID | None]
) -> Mapping[UUID, PersonRefValue]:
    ids = {actor_id for actor_id in actor_ids if actor_id is not None}
    return await people.get_person_refs(ids) if ids else {}


def build_actor(
    actor_kind: str,
    actor_id: UUID | None,
    role: str | None,
    is_emergency: bool,
    people: Mapping[UUID, PersonRefValue],
) -> AuditActorDto:
    person = people.get(actor_id) if actor_id is not None else None
    name = None if person is None or person.is_deleted else person.display_name
    return AuditActorDto(
        actor_kind=actor_kind,
        user_id=actor_id,
        display_name=name,
        role=role,
        is_emergency=is_emergency,
    )
