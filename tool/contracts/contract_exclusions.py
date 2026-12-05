"""Served operations the contract check does not compare, as (method, path).

EXCLUDED_OPERATIONS is empty since the users template was retired (story 3-11); never add an
entry. ROOT_OPERATIONS are the operations served outside /v1 on purpose; the contract does not
describe them.
WEBSOCKET_OPERATIONS are the WebSocket handshakes the application serves. OpenAPI cannot describe
a WebSocket route, so the contract check compares each one with the contract's GET operation of
the same path instead of passing it to oasdiff; they are compared, not excluded.
"""

EXCLUDED_OPERATIONS: tuple[tuple[str, str], ...] = ()

ROOT_OPERATIONS: tuple[tuple[str, str], ...] = (
    ("GET", "/health"),
    ("GET", "/health/ready"),
)

SKIPPED_OPERATIONS: tuple[tuple[str, str], ...] = EXCLUDED_OPERATIONS + ROOT_OPERATIONS

WEBSOCKET_OPERATIONS: tuple[tuple[str, str], ...] = (("GET", "/v1/chats/ws"),)
