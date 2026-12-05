"""The chats routes stay behind the default restricted-session gate (Q-CHATS-1; AD-18): a
suspended or banned session is refused with ACCOUNT_SUSPENDED / ACCOUNT_BANNED before any chat
code runs, and no chats operation opts in with `x-allow-restricted-session`."""

from app.main import create_app
from tests.restricted_sessions import route_declarations


def test_every_chats_route_declares_the_default_gate_and_no_restricted_opt_in() -> None:
    chats_routes = [
        declaration
        for declaration in route_declarations(create_app().routes)
        if declaration.path.startswith("/v1/chats")
    ]

    assert {(item.method, item.path) for item in chats_routes} >= {
        ("get", "/v1/chats/events/{event_id}/chat"),
        ("get", "/v1/chats/{chat_id}"),
        ("get", "/v1/chats/{chat_id}/messages"),
    }
    for declaration in chats_routes:
        assert declaration.declares_gate, declaration.describe()
        assert not declaration.allows_restricted_session, declaration.describe()
        assert not declaration.declares_unguarded_authentication, declaration.describe()
