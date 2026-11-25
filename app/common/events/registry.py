from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from app.common.events.envelope import EVENT_NAME_PATTERN, EventDefinition, event_module
from app.common.events.jobs import JOB_NAME_PATTERN, JobDefinition
from app.common.events.subscriber import SUBSCRIBER_NAME_PATTERN, Subscriber

EventKey = tuple[str, int]


class RegistryError(ValueError):
    """A defect in the event, subscriber or job registration. Raised at startup."""


@dataclass(frozen=True)
class EventRegistry:
    definitions: frozenset[EventDefinition]

    @classmethod
    def build(cls, module_events: Mapping[str, Iterable[EventDefinition]]) -> EventRegistry:
        """Collect every module's events. Only the module in the first segment may declare one."""
        seen: set[EventKey] = set()
        for module, definitions in module_events.items():
            for definition in definitions:
                name = definition.name
                if not isinstance(name, str) or EVENT_NAME_PATTERN.fullmatch(name) is None:
                    raise RegistryError(
                        f"event {name!r} of module {module} is not named "
                        "<module>.<entity>.<past_verb>"
                    )
                if event_module(name) != module:
                    raise RegistryError(f"event {name} is declared by module {module}")
                if definition.version < 1:
                    raise RegistryError(f"event {name} has version {definition.version}")
                key = (name, definition.version)
                if key in seen:
                    raise RegistryError(f"event {name} v{definition.version} is declared twice")
                seen.add(key)
        return cls(frozenset(EventDefinition(name=name, version=version) for name, version in seen))

    def has(self, name: str, version: int) -> bool:
        return EventDefinition(name=name, version=version) in self.definitions


@dataclass(frozen=True)
class SubscriberRegistry:
    by_name: Mapping[str, Subscriber]
    by_event: Mapping[EventKey, tuple[Subscriber, ...]]

    @classmethod
    def build(cls, subscribers: Iterable[Subscriber], events: EventRegistry) -> SubscriberRegistry:
        by_name: dict[str, Subscriber] = {}
        by_event: dict[EventKey, list[Subscriber]] = {}
        for subscriber in subscribers:
            name = getattr(subscriber, "name", None)
            if not isinstance(name, str) or SUBSCRIBER_NAME_PATTERN.fullmatch(name) is None:
                raise RegistryError(
                    f"subscriber {name!r} ({type(subscriber).__qualname__}) is not named "
                    "<module>.<reaction>"
                )
            if name in by_name:
                raise RegistryError(f"subscriber {name} is registered twice")
            event_name = getattr(subscriber, "event_name", None)
            event_version = getattr(subscriber, "event_version", None)
            if (
                not isinstance(event_name, str)
                or not isinstance(event_version, int)
                or not events.has(event_name, event_version)
            ):
                raise RegistryError(
                    f"subscriber {name} listens to the unknown event "
                    f"{event_name!r} v{event_version!r}"
                )
            by_name[name] = subscriber
            by_event.setdefault((event_name, event_version), []).append(subscriber)
        return cls(
            by_name=by_name,
            by_event={key: tuple(listeners) for key, listeners in by_event.items()},
        )

    def for_event(self, name: str, version: int) -> tuple[Subscriber, ...]:
        return self.by_event.get((name, version), ())

    def get(self, name: str) -> Subscriber | None:
        return self.by_name.get(name)


@dataclass(frozen=True)
class JobRegistry:
    by_name: Mapping[str, JobDefinition]

    @classmethod
    def build(cls, definitions: Iterable[JobDefinition]) -> JobRegistry:
        by_name: dict[str, JobDefinition] = {}
        for definition in definitions:
            name = definition.name
            if not isinstance(name, str) or JOB_NAME_PATTERN.fullmatch(name) is None:
                raise RegistryError(f"job {name!r} is not named <module>.<job>")
            if name in by_name:
                raise RegistryError(f"job {name} is declared twice")
            by_name[name] = definition
        return cls(by_name=by_name)

    def get(self, name: str) -> JobDefinition | None:
        return self.by_name.get(name)

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(sorted(self.by_name))
