"""Served operations the contract check does not compare, as (method, path).

EXCLUDED_OPERATIONS is empty since the users template was retired (story 3-11); never add an
entry. ROOT_OPERATIONS are the operations served outside /v1 on purpose; the contract does not
describe them.
"""

EXCLUDED_OPERATIONS: tuple[tuple[str, str], ...] = ()

ROOT_OPERATIONS: tuple[tuple[str, str], ...] = (
    ("GET", "/health"),
    ("GET", "/health/ready"),
)

SKIPPED_OPERATIONS: tuple[tuple[str, str], ...] = EXCLUDED_OPERATIONS + ROOT_OPERATIONS
