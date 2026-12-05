import pytest

from app.modules.notifications.domain.rules.push_tokens import is_valid_push_token

FCM_LIKE = "dGVzdC1kZXZpY2U6APA91bH" + "x" * 140


@pytest.mark.parametrize("token", [FCM_LIKE, "a" * 16, "abc_DEF-123:xyz.0" + "q" * 10, "z" * 4096])
def test_fcm_shaped_tokens_are_valid(token: str) -> None:
    assert is_valid_push_token(token)


@pytest.mark.parametrize(
    "token",
    ["", "a" * 15, "z" * 4097, "has space in the token", "line\nbreak-token-xxxx", "emoji😀" * 4],
)
def test_malformed_tokens_are_invalid(token: str) -> None:
    assert not is_valid_push_token(token)
