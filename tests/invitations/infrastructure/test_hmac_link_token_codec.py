from uuid import uuid4

import pytest

from app.modules.invitations.infrastructure.integrations.hmac_link_token_codec import (
    HmacLinkTokenCodec,
)

KEY = "synthetic-private-link-hmac-key-of-32-bytes"


def test_a_token_decodes_to_its_link_id() -> None:
    codec = HmacLinkTokenCodec(KEY)
    link_id = uuid4()

    assert codec.decode(codec.encode(link_id)) == link_id


def test_the_token_is_43_url_safe_characters_and_stable() -> None:
    codec = HmacLinkTokenCodec(KEY)
    link_id = uuid4()
    token = codec.encode(link_id)

    assert len(token) == 43
    assert token == codec.encode(link_id)
    assert token.replace("-", "").replace("_", "").isalnum()
    assert token != HmacLinkTokenCodec("another-private-link-hmac-key-32-bytes!").encode(link_id)


def test_a_token_under_another_key_or_with_a_changed_character_is_refused() -> None:
    codec = HmacLinkTokenCodec(KEY)
    token = codec.encode(uuid4())
    flipped = ("A" if token[0] != "A" else "B") + token[1:]

    assert HmacLinkTokenCodec("another-private-link-hmac-key-32-bytes!").decode(token) is None
    assert codec.decode(flipped) is None


@pytest.mark.parametrize("token", ["", "short", "!!!!", "a" * 43, "a" * 100, "é" * 43])
def test_any_other_shape_is_refused(token: str) -> None:
    assert HmacLinkTokenCodec(KEY).decode(token) is None
