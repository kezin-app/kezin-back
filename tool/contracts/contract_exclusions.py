"""Served operations the contract check does not compare, as (method, path).

EXCLUDED_OPERATIONS is empty since the users template was retired (story 3-11); never add an
entry. ROOT_OPERATIONS are the operations served outside /v1 on purpose; the contract does not
describe them.
WEBSOCKET_OPERATIONS are the WebSocket handshakes the application serves. OpenAPI cannot describe
a WebSocket route, so the contract check requires each served one to be declared here and to have
the contract's GET operation of the same path, and each declared one to be served; the frames are
not compared by oasdiff. They are checked, not excluded.
"""

EXCLUDED_OPERATIONS: tuple[tuple[str, str], ...] = ()

ROOT_OPERATIONS: tuple[tuple[str, str], ...] = (
    ("GET", "/health"),
    ("GET", "/health/ready"),
)

SKIPPED_OPERATIONS: tuple[tuple[str, str], ...] = EXCLUDED_OPERATIONS + ROOT_OPERATIONS

WEBSOCKET_OPERATIONS: tuple[tuple[str, str], ...] = (("GET", "/v1/chats/ws"),)
