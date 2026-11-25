"""Served operations the contract check does not compare, as (method, path).

EXCLUDED_OPERATIONS is shrink-only: remove an entry in the story that replaces the template
route with the contract's operation; never add one. ROOT_OPERATIONS are the operations served
outside /v1 on purpose; the contract does not describe them.

Three excluded template routes, GET /v1/auth/sessions, DELETE /v1/auth/sessions/{session_id} and
GET /v1/users/me, are deliberately opted into restricted sessions because the contract marks the
same method and path with x-allow-restricted-session; their restricted-session agreement is still
checked in tests/restricted_sessions.py.
"""

EXCLUDED_OPERATIONS: tuple[tuple[str, str], ...] = (
    ("POST", "/v1/auth/login"),
    ("POST", "/v1/auth/verify-email"),
    ("POST", "/v1/auth/refresh"),
    ("GET", "/v1/auth/sessions"),
    ("DELETE", "/v1/auth/sessions"),
    ("DELETE", "/v1/auth/sessions/{session_id}"),
    ("PATCH", "/v1/auth/device/notifications"),
    ("POST", "/v1/auth/logout"),
    ("GET", "/v1/users"),
    ("GET", "/v1/users/me"),
    ("GET", "/v1/users/me/profile"),
    ("POST", "/v1/users/me/profile"),
    ("PATCH", "/v1/users/me/profile"),
    ("PUT", "/v1/users/me/avatar"),
    ("DELETE", "/v1/users/me/avatar"),
    ("GET", "/v1/users/me/preferences"),
    ("POST", "/v1/users/me/preferences"),
    ("PATCH", "/v1/users/me/preferences"),
    ("POST", "/v1/users/me/delete-request"),
    ("GET", "/v1/users/{user_id}"),
    ("GET", "/v1/users/{user_id}/profile"),
    ("PATCH", "/v1/users/{user_id}/role"),
    ("PATCH", "/v1/users/{user_id}/status"),
    ("POST", "/v1/users/{user_id}/approve-deletion-request"),
)

ROOT_OPERATIONS: tuple[tuple[str, str], ...] = (
    ("GET", "/health"),
    ("GET", "/health/ready"),
)

SKIPPED_OPERATIONS: tuple[tuple[str, str], ...] = EXCLUDED_OPERATIONS + ROOT_OPERATIONS
