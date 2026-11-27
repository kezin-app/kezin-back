"""Served operations the contract check does not compare, as (method, path).

EXCLUDED_OPERATIONS is shrink-only: remove an entry in the story that replaces the template
route with the contract's operation; never add one. ROOT_OPERATIONS are the operations served
outside /v1 on purpose; the contract does not describe them.
"""

EXCLUDED_OPERATIONS: tuple[tuple[str, str], ...] = (
    ("GET", "/v1/users"),
    ("POST", "/v1/users/me/profile"),
    ("PUT", "/v1/users/me/avatar"),
    ("DELETE", "/v1/users/me/avatar"),
)

ROOT_OPERATIONS: tuple[tuple[str, str], ...] = (
    ("GET", "/health"),
    ("GET", "/health/ready"),
)

SKIPPED_OPERATIONS: tuple[tuple[str, str], ...] = EXCLUDED_OPERATIONS + ROOT_OPERATIONS
