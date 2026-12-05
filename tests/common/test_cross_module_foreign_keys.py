import sys
from pathlib import Path
from types import ModuleType

import pytest
from sqlalchemy import Column, ForeignKey, ForeignKeyConstraint, Integer, MetaData, Table
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from tests.table_ownership import (
    CROSS_OWNER_FOREIGN_KEY_ALLOWLIST,
    PLATFORM_OWNER,
    ForeignKeyColumn,
    TableOwnershipError,
    cross_owner_foreign_keys,
    describe_foreign_keys,
    metadata_foreign_keys,
    owner_of,
    table_owners,
    unknown_tables,
)

INITIAL_ALLOWLIST = {
    ForeignKeyColumn("user_devices", "user_id", "users", "id"),
    ForeignKeyColumn("user_sessions", "user_id", "users", "id"),
}
_LIVE_MODELS: list[type] = []


def _synthetic_module(directory: Path, name: str, source: str, **attributes: object) -> ModuleType:
    source_file = directory / f"{name}.py"
    source_file.write_text(source, encoding="utf-8")
    module = ModuleType(name)
    module.__file__ = str(source_file)
    vars(module).update(attributes)
    return module


def _core_table(metadata: MetaData, name: str) -> Table:
    return Table(name, metadata, Column("id", Integer, primary_key=True))


def _synthetic_base() -> type[DeclarativeBase]:
    class SyntheticBase(DeclarativeBase):
        pass

    return SyntheticBase


def _mapped_class(
    base: type[DeclarativeBase],
    class_name: str,
    table_name: str,
    module_name: str,
    referred: str | None = None,
) -> type:
    attributes: dict[str, object] = {
        "__tablename__": table_name,
        "__module__": module_name,
        "__annotations__": {"id": Mapped[int]},
        "id": mapped_column(Integer, primary_key=True),
    }
    if referred is not None:
        attributes["__annotations__"] = {"id": Mapped[int], "parent_id": Mapped[int]}
        attributes["parent_id"] = mapped_column(ForeignKey(referred))
    model = type(class_name, (base,), attributes)
    _LIVE_MODELS.append(model)
    return model


def test_allowlist_only_shrinks_from_the_template_foreign_keys() -> None:
    assert CROSS_OWNER_FOREIGN_KEY_ALLOWLIST <= INITIAL_ALLOWLIST


def test_allowlist_is_empty_once_the_template_auth_tables_are_dropped() -> None:
    assert CROSS_OWNER_FOREIGN_KEY_ALLOWLIST == frozenset()


def test_model_metadata_has_no_unlisted_cross_owner_foreign_key() -> None:
    from app.core.database import Base, load_model_metadata

    load_model_metadata()
    owners = table_owners(Base.metadata, Base.registry, sys.modules)
    crossing = cross_owner_foreign_keys(metadata_foreign_keys(Base.metadata), owners)

    assert {
        "users": "users",
        "auth_identities": "auth",
        "auth_sessions": "auth",
        "auth_staff_credentials": "auth",
        "auth_user_activity_days": "auth",
        "events": "events",
        "event_photos": "events",
        "event_changes": "events",
        "event_state_transitions": "events",
        "event_saves": "events",
        "block": "blocks",
        "places": "places",
        "place_hours_exceptions": "places",
        "place_photos": "places",
        "place_categories": "places",
    }.items() <= owners.items()
    assert describe_foreign_keys(crossing - CROSS_OWNER_FOREIGN_KEY_ALLOWLIST, owners) == []
    assert describe_foreign_keys(CROSS_OWNER_FOREIGN_KEY_ALLOWLIST - crossing, owners) == []


def test_mapped_tables_are_owned_by_the_module_that_declares_the_model() -> None:
    base = _synthetic_base()
    _mapped_class(base, "Order", "orders", "app.modules.alpha.infrastructure.sqlalchemy_models")
    _mapped_class(base, "Invoice", "invoices", "app.modules.beta.infrastructure.sqlalchemy_models")
    _mapped_class(base, "OutboxRow", "outbox_rows", "app.core.outbox.models")

    owners = table_owners(base.metadata, base.registry, {})

    assert owners == {"orders": "alpha", "invoices": "beta", "outbox_rows": PLATFORM_OWNER}
    with pytest.raises(TableOwnershipError, match="alembic_version"):
        owner_of("alembic_version", owners)


def test_core_tables_are_owned_by_the_module_that_declares_them(tmp_path: Path) -> None:
    base = _synthetic_base()
    order_model = _mapped_class(
        base, "Order", "orders", "app.modules.alpha.infrastructure.sqlalchemy_models"
    )
    order_tags = _core_table(base.metadata, "order_tags")
    job_rows = _core_table(base.metadata, "job_rows")
    foreign_table = _core_table(MetaData(), "elsewhere")
    loaded_modules = {
        "app.modules.alpha.infrastructure.sqlalchemy_models": _synthetic_module(
            tmp_path,
            "alpha_models",
            "order_tags: Table = Table('order_tags', metadata)\nelsewhere = Table('elsewhere')\n",
            Order=order_model,
            order_tags=order_tags,
            elsewhere=foreign_table,
        ),
        "app.modules.beta.infrastructure.repositories": _synthetic_module(
            tmp_path,
            "beta_repositories",
            "from app.modules.alpha.infrastructure.sqlalchemy_models import Order\n"
            "orders = Order.__table__\n",
            orders=order_model.__table__,
        ),
        "app.core.jobs": _synthetic_module(
            tmp_path, "core_jobs", "job_rows = Table('job_rows', metadata)\n", job_rows=job_rows
        ),
        "app.modules.unloaded": None,
    }

    owners = table_owners(base.metadata, base.registry, loaded_modules)

    assert owners == {"orders": "alpha", "order_tags": "alpha", "job_rows": PLATFORM_OWNER}


def test_platform_table_referenced_by_two_modules_stays_a_platform_table(tmp_path: Path) -> None:
    base = _synthetic_base()
    outbox_events = _core_table(base.metadata, "outbox_events")
    importing_source = "from app.core.outbox.tables import outbox_events\n"
    loaded_modules = {
        "app.core.outbox.tables": _synthetic_module(
            tmp_path,
            "outbox_tables",
            "if True:\n    outbox_events = Table('outbox_events', metadata)\n",
            outbox_events=outbox_events,
        ),
        "app.modules.alpha.infrastructure.outbox": _synthetic_module(
            tmp_path, "alpha_outbox", importing_source, outbox_events=outbox_events
        ),
        "app.modules.beta.infrastructure.outbox": _synthetic_module(
            tmp_path, "beta_outbox", importing_source, outbox_events=outbox_events
        ),
    }

    owners = table_owners(base.metadata, base.registry, loaded_modules)

    assert owners == {"outbox_events": PLATFORM_OWNER}


def test_module_table_referenced_by_the_composition_root_stays_a_module_table(
    tmp_path: Path,
) -> None:
    base = _synthetic_base()
    order_tags = _core_table(base.metadata, "order_tags")
    loaded_modules = {
        "app.modules.alpha.infrastructure.tables": _synthetic_module(
            tmp_path,
            "alpha_tables",
            "order_tags = Table('order_tags', metadata)\n",
            order_tags=order_tags,
        ),
        "app.core.dependencies": _synthetic_module(
            tmp_path,
            "core_dependencies",
            "from app.modules.alpha.infrastructure.tables import order_tags\n",
            order_tags=order_tags,
        ),
    }

    assert table_owners(base.metadata, base.registry, loaded_modules) == {"order_tags": "alpha"}


@pytest.mark.parametrize(
    "source",
    [
        "def build():\n    hidden_rows = Table('hidden_rows', metadata)\n",
        "class Holder:\n    hidden_rows = Table('hidden_rows', metadata)\n",
        "TABLES = [Table('hidden_rows', metadata)]\n",
        "from app.core.elsewhere import hidden_rows\n",
    ],
)
def test_core_table_without_a_module_level_declaration_is_rejected(
    tmp_path: Path,
    source: str,
) -> None:
    base = _synthetic_base()
    hidden_rows = _core_table(base.metadata, "hidden_rows")
    loaded_modules = {
        "app.modules.alpha.infrastructure.tables": _synthetic_module(
            tmp_path, "alpha_tables", source, hidden_rows=hidden_rows
        ),
    }

    with pytest.raises(TableOwnershipError, match="hidden_rows"):
        table_owners(base.metadata, base.registry, loaded_modules)


def test_table_declared_by_two_owners_is_rejected(tmp_path: Path) -> None:
    base = _synthetic_base()
    shared = _core_table(base.metadata, "shared_rows")
    source = "shared_rows = Table('shared_rows', metadata)\n"
    loaded_modules = {
        "app.modules.alpha.infrastructure.tables": _synthetic_module(
            tmp_path, "alpha_tables", source, shared_rows=shared
        ),
        "app.modules.beta.infrastructure.tables": _synthetic_module(
            tmp_path, "beta_tables", source, shared_rows=shared
        ),
    }

    with pytest.raises(TableOwnershipError, match=r"shared_rows.*alpha.*beta"):
        table_owners(base.metadata, base.registry, loaded_modules)


def test_migrated_table_unknown_to_the_models_is_reported() -> None:
    owners = {"orders": "alpha", "outbox_events": PLATFORM_OWNER}
    migrated = {"orders", "outbox_events", "alembic_version", "spatial_ref_sys", "stray_rows"}

    assert unknown_tables(migrated, owners, {"alembic_version", "spatial_ref_sys"}) == [
        "stray_rows"
    ]
    assert unknown_tables({"orders"}, owners, ()) == []


def test_foreign_key_between_modules_is_reported_with_both_columns() -> None:
    base = _synthetic_base()
    _mapped_class(base, "Order", "orders", "app.modules.alpha.infrastructure.sqlalchemy_models")
    _mapped_class(
        base,
        "Invoice",
        "invoices",
        "app.modules.beta.infrastructure.sqlalchemy_models",
        referred="orders.id",
    )
    owners = table_owners(base.metadata, base.registry, {})

    crossing = cross_owner_foreign_keys(metadata_foreign_keys(base.metadata), owners)

    assert describe_foreign_keys(crossing, owners) == [
        "invoices.parent_id -> orders.id (beta -> alpha)"
    ]


def test_foreign_key_between_a_module_and_a_platform_table_is_reported() -> None:
    foreign_keys = {
        ForeignKeyColumn("orders", "outbox_id", "outbox_events", "outbox_id"),
        ForeignKeyColumn("outbox_dead_letters", "order_id", "orders", "id"),
    }

    owners = {
        "orders": "alpha",
        "outbox_events": PLATFORM_OWNER,
        "outbox_dead_letters": PLATFORM_OWNER,
    }

    assert cross_owner_foreign_keys(foreign_keys, owners) == foreign_keys


def test_foreign_key_of_a_table_without_an_owner_is_rejected() -> None:
    foreign_keys = {ForeignKeyColumn("stray_rows", "order_id", "orders", "id")}

    with pytest.raises(TableOwnershipError, match="stray_rows"):
        cross_owner_foreign_keys(foreign_keys, {"orders": "alpha"})


def test_foreign_key_inside_one_owner_is_accepted() -> None:
    base = _synthetic_base()
    _mapped_class(base, "Order", "orders", "app.modules.alpha.infrastructure.sqlalchemy_models")
    _mapped_class(
        base,
        "OrderLine",
        "order_lines",
        "app.modules.alpha.infrastructure.sqlalchemy_models",
        referred="orders.id",
    )
    owners = table_owners(base.metadata, base.registry, {}) | {
        "event_inbox": PLATFORM_OWNER,
        "outbox_events": PLATFORM_OWNER,
    }
    platform_foreign_key = ForeignKeyColumn(
        "event_inbox", "outbox_id", "outbox_events", "outbox_id"
    )

    foreign_keys = metadata_foreign_keys(base.metadata) | {platform_foreign_key}

    assert cross_owner_foreign_keys(foreign_keys, owners) == set()


def test_composite_foreign_key_is_listed_per_column() -> None:
    metadata = MetaData()
    Table(
        "parents",
        metadata,
        Column("tenant_id", Integer, primary_key=True),
        Column("id", Integer, primary_key=True),
    )
    Table(
        "children",
        metadata,
        Column("tenant_id", Integer),
        Column("parent_id", Integer),
        ForeignKeyConstraint(["tenant_id", "parent_id"], ["parents.tenant_id", "parents.id"]),
    )

    assert metadata_foreign_keys(metadata) == {
        ForeignKeyColumn("children", "tenant_id", "parents", "tenant_id"),
        ForeignKeyColumn("children", "parent_id", "parents", "id"),
    }
