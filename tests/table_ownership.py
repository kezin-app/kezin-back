import ast
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

from sqlalchemy import MetaData, Table, inspect, text
from sqlalchemy.engine import Connection
from sqlalchemy.engine.reflection import Inspector
from sqlalchemy.orm import registry as orm_registry

from migrations.third_party import PROCRASTINATE_TABLES

PLATFORM_OWNER = "platform"
MIGRATION_BOOKKEEPING_TABLES = frozenset({"alembic_version"})
# Third-party schema applied by a revision and mapped by no model: procrastinate's job queue.
# Named table by table, so any other unmapped table still fails the ownership check.
THIRD_PARTY_SCHEMA_TABLES: frozenset[str] = PROCRASTINATE_TABLES
_EXTENSION_OWNED_TABLES = """
    SELECT relation.relname
    FROM pg_depend AS dependency
    JOIN pg_class AS relation ON relation.oid = dependency.objid
    JOIN pg_namespace AS namespace ON namespace.oid = relation.relnamespace
    WHERE dependency.classid = 'pg_class'::regclass
      AND dependency.refclassid = 'pg_extension'::regclass
      AND dependency.deptype = 'e'
      AND relation.relkind IN ('r', 'p')
      AND namespace.nspname = :schema
"""
MODULES_PACKAGE_PREFIX = "app.modules."


class TableOwnershipError(ValueError):
    pass


@dataclass(frozen=True, order=True)
class ForeignKeyColumn:
    table: str
    column: str
    referred_table: str
    referred_column: str

    def describe(self) -> str:
        return f"{self.table}.{self.column} -> {self.referred_table}.{self.referred_column}"


CROSS_OWNER_FOREIGN_KEY_ALLOWLIST: frozenset[ForeignKeyColumn] = frozenset(
    {
        ForeignKeyColumn("user_devices", "user_id", "users", "id"),
        ForeignKeyColumn("user_sessions", "user_id", "users", "id"),
    }
)


def _module_owner(module_name: str) -> str | None:
    if not module_name.startswith(MODULES_PACKAGE_PREFIX):
        return None
    return module_name[len(MODULES_PACKAGE_PREFIX) :].split(".", 1)[0]


def _mapped_table_owners(mapper_registry: orm_registry) -> dict[str, set[str]]:
    owners: dict[str, set[str]] = {}
    for mapper in mapper_registry.mappers:
        table = mapper.local_table
        if not isinstance(table, Table):
            continue
        owner = _module_owner(mapper.class_.__module__) or PLATFORM_OWNER
        owners.setdefault(table.name, set()).add(owner)
    return owners


def _module_level_assignments(statements: Iterable[ast.stmt]) -> set[str]:
    names: set[str] = set()
    pending: list[ast.AST] = list(statements)
    while pending:
        node = pending.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
        pending.extend(ast.iter_child_nodes(node))
    return names


def _declared_names(module: ModuleType) -> set[str]:
    source_file = getattr(module, "__file__", None)
    if not source_file or not source_file.endswith(".py"):
        return set()
    try:
        source = Path(source_file).read_text(encoding="utf-8")
    except OSError:
        return set()
    return _module_level_assignments(ast.parse(source, filename=source_file).body)


def _core_table_owners(
    metadata: MetaData,
    loaded_modules: Mapping[str, ModuleType | None],
    mapped_tables: set[str],
) -> dict[str, set[str]]:
    owners: dict[str, set[str]] = {}
    for module_name, module in list(loaded_modules.items()):
        if module is None:
            continue
        exposed = {
            name: value
            for name, value in list(vars(module).items())
            if isinstance(value, Table)
            and value.metadata is metadata
            and value.name not in mapped_tables
        }
        if not exposed:
            continue
        declared_names = _declared_names(module)
        owner = _module_owner(module_name) or PLATFORM_OWNER
        for name, table in exposed.items():
            if name in declared_names:
                owners.setdefault(table.name, set()).add(owner)
    return owners


def table_owners(
    metadata: MetaData,
    mapper_registry: orm_registry,
    loaded_modules: Mapping[str, ModuleType | None],
) -> dict[str, str]:
    candidates = _mapped_table_owners(mapper_registry)
    for table_name, owners in _core_table_owners(metadata, loaded_modules, set(candidates)).items():
        candidates.setdefault(table_name, set()).update(owners)

    contested = {
        table_name: sorted(owners) for table_name, owners in candidates.items() if len(owners) > 1
    }
    if contested:
        raise TableOwnershipError(f"tables with more than one owner: {contested}")
    undeclared = sorted(set(metadata.tables) - set(candidates))
    if undeclared:
        raise TableOwnershipError(
            f"tables without a mapped class or a module-level Table declaration: {undeclared}"
        )
    return {table_name: next(iter(owners)) for table_name, owners in candidates.items()}


def owner_of(table_name: str, owners: Mapping[str, str]) -> str:
    try:
        return owners[table_name]
    except KeyError:
        raise TableOwnershipError(f"table {table_name} has no known owner") from None


def unknown_tables(
    migrated_tables: Iterable[str],
    owners: Mapping[str, str],
    ignored_tables: Iterable[str],
) -> list[str]:
    return sorted(set(migrated_tables) - set(owners) - set(ignored_tables))


def metadata_foreign_keys(metadata: MetaData) -> set[ForeignKeyColumn]:
    return {
        ForeignKeyColumn(
            table=table.name,
            column=foreign_key.parent.name,
            referred_table=foreign_key.column.table.name,
            referred_column=foreign_key.column.name,
        )
        for table in metadata.tables.values()
        for foreign_key in table.foreign_keys
    }


def reflected_tables(connection: Connection, schema: str = "public") -> set[str]:
    return set(inspect(connection).get_table_names(schema=schema))


def extension_owned_tables(connection: Connection, schema: str = "public") -> set[str]:
    return set(connection.execute(text(_EXTENSION_OWNED_TABLES), {"schema": schema}).scalars())


def reflected_foreign_keys(connection: Connection, schema: str = "public") -> set[ForeignKeyColumn]:
    inspector: Inspector = inspect(connection)
    foreign_keys: set[ForeignKeyColumn] = set()
    for table_name in inspector.get_table_names(schema=schema):
        reflected: list[Any] = list(inspector.get_foreign_keys(table_name, schema=schema))
        for foreign_key in reflected:
            for column, referred_column in zip(
                foreign_key["constrained_columns"],
                foreign_key["referred_columns"],
                strict=True,
            ):
                foreign_keys.add(
                    ForeignKeyColumn(
                        table=table_name,
                        column=column,
                        referred_table=foreign_key["referred_table"],
                        referred_column=referred_column,
                    )
                )
    return foreign_keys


def cross_owner_foreign_keys(
    foreign_keys: Iterable[ForeignKeyColumn],
    owners: Mapping[str, str],
) -> set[ForeignKeyColumn]:
    return {
        foreign_key
        for foreign_key in foreign_keys
        if owner_of(foreign_key.table, owners) != owner_of(foreign_key.referred_table, owners)
    }


def describe_foreign_keys(
    foreign_keys: Iterable[ForeignKeyColumn],
    owners: Mapping[str, str],
) -> list[str]:
    return [
        f"{foreign_key.describe()} "
        f"({owner_of(foreign_key.table, owners)} -> "
        f"{owner_of(foreign_key.referred_table, owners)})"
        for foreign_key in sorted(foreign_keys)
    ]
