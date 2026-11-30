import asyncio
from typing import Any

import pytest

from app.core.storage import ObjectStorage
from app.modules.media.infrastructure.integrations.s3_upload_url_signer import S3UploadUrlSigner


class RecordingPresignClient:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def generate_presigned_url(self, operation: str, **kwargs: Any) -> str:
        self.calls.append({"operation": operation, **kwargs})
        return "https://store.example.test/signed"


def _storage(client: RecordingPresignClient) -> ObjectStorage:
    return ObjectStorage(
        client=object(), presign_client=client, bucket="b", presign_expire_seconds=900
    )


def test_the_length_is_signed_and_returned_as_a_header() -> None:
    client = RecordingPresignClient()

    target = asyncio.run(
        S3UploadUrlSigner(_storage(client)).sign_put(
            "staging/x", content_type="image/png", content_length=1234, ttl_seconds=900
        )
    )

    (call,) = client.calls
    assert call["Params"] == {
        "Bucket": "b",
        "Key": "staging/x",
        "ContentType": "image/png",
        "ContentLength": 1234,
    }
    assert call["ExpiresIn"] == 900
    assert target.method == "PUT"
    assert dict(target.headers) == {"Content-Type": "image/png", "Content-Length": "1234"}


def test_a_length_below_one_is_refused() -> None:
    with pytest.raises(ValueError):
        asyncio.run(
            _storage(RecordingPresignClient()).presign_put("k", "image/png", content_length=0)
        )


def test_without_a_length_the_default_headers_are_unchanged() -> None:
    client = RecordingPresignClient()

    upload = asyncio.run(_storage(client).presign_put("k", "image/png"))

    assert dict(upload.headers) == {"Content-Type": "image/png"}
    assert "ContentLength" not in client.calls[0]["Params"]
