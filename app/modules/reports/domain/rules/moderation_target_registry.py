"""The registry of `ModerationTargetReader`s keyed by target type (`_ports.md`; rubric F17).

Every target type except `platform` (a complaint about the service, with no target object) needs
exactly one reader, so a type nobody implements fails at startup and not on the first report.
"""

from collections.abc import Iterable, Mapping

from app.common.contracts.moderation_targets import ModerationTargetReader
from app.modules.reports.domain.enums import TargetType
from app.modules.reports.domain.exceptions import ModerationTargetReaderRegistryError

TYPES_WITH_READER: frozenset[str] = frozenset(
    target_type.value for target_type in TargetType if target_type is not TargetType.PLATFORM
)


def build_moderation_target_registry(
    readers: Iterable[ModerationTargetReader],
) -> Mapping[str, ModerationTargetReader]:
    registry: dict[str, ModerationTargetReader] = {}
    for reader in readers:
        for target_type in sorted(reader.supported_types):
            if target_type not in TYPES_WITH_READER:
                raise ModerationTargetReaderRegistryError(
                    f"{type(reader).__name__} serves unknown target type {target_type!r}"
                )
            if target_type in registry:
                raise ModerationTargetReaderRegistryError(
                    f"target type {target_type!r} has two readers: "
                    f"{type(registry[target_type]).__name__} and {type(reader).__name__}"
                )
            registry[target_type] = reader
    missing = sorted(TYPES_WITH_READER - registry.keys())
    if missing:
        raise ModerationTargetReaderRegistryError(
            f"no ModerationTargetReader for target types {missing}"
        )
    return registry
