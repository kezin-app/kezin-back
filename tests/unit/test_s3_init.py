from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest
from botocore.exceptions import ClientError

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tool" / "local"))

import s3_init  # noqa: E402

BUCKET = "synthetic-bucket"
RULE = s3_init.cors_rule(["http://localhost:3000"])


def client_error(code: str, operation: str) -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": "synthetic"}}, operation)


class FakeS3Client:
    def __init__(
        self,
        *,
        bucket_exists: bool,
        cors_rules: list[dict[str, Any]] | None = None,
        head_error_code: str = "404",
        cors_error_code: str = "NoSuchCORSConfiguration",
    ) -> None:
        self.bucket_exists = bucket_exists
        self.cors_rules = cors_rules
        self.head_error_code = head_error_code
        self.cors_error_code = cors_error_code
        self.created_buckets: list[str] = []
        self.applied_cors: list[dict[str, Any]] = []

    def head_bucket(self, *, Bucket: str) -> dict[str, Any]:
        if not self.bucket_exists:
            raise client_error(self.head_error_code, "HeadBucket")
        return {}

    def create_bucket(self, *, Bucket: str) -> dict[str, Any]:
        self.created_buckets.append(Bucket)
        self.bucket_exists = True
        return {}

    def get_bucket_cors(self, *, Bucket: str) -> dict[str, Any]:
        if self.cors_rules is None:
            raise client_error(self.cors_error_code, "GetBucketCors")
        return {"CORSRules": self.cors_rules}

    def put_bucket_cors(self, *, Bucket: str, CORSConfiguration: dict[str, Any]) -> dict[str, Any]:
        self.applied_cors.append(CORSConfiguration)
        self.cors_rules = CORSConfiguration["CORSRules"]
        return {}


def test_missing_bucket_and_cors_rule_are_created() -> None:
    client = FakeS3Client(bucket_exists=False)

    assert s3_init.ensure_bucket(client, BUCKET) is True
    assert s3_init.ensure_cors_rule(client, BUCKET, RULE) is True
    assert client.created_buckets == [BUCKET]
    assert client.applied_cors == [{"CORSRules": [RULE]}]


def test_existing_bucket_and_matching_cors_rule_are_left_untouched() -> None:
    reordered_rule = {**RULE, "AllowedMethods": list(reversed(RULE["AllowedMethods"]))}
    client = FakeS3Client(bucket_exists=True, cors_rules=[reordered_rule])

    assert s3_init.ensure_bucket(client, BUCKET) is False
    assert s3_init.ensure_cors_rule(client, BUCKET, RULE) is False
    assert client.created_buckets == []
    assert client.applied_cors == []


def test_different_cors_rule_is_replaced() -> None:
    stale_rule = s3_init.cors_rule(["http://stale.example"])
    client = FakeS3Client(bucket_exists=True, cors_rules=[stale_rule])

    assert s3_init.ensure_cors_rule(client, BUCKET, RULE) is True
    assert client.applied_cors == [{"CORSRules": [RULE]}]


def test_bucket_check_failure_other_than_missing_is_not_treated_as_missing() -> None:
    client = FakeS3Client(bucket_exists=False, head_error_code="403")

    with pytest.raises(ClientError):
        s3_init.ensure_bucket(client, BUCKET)
    assert client.created_buckets == []


def test_cors_check_failure_other_than_missing_is_not_treated_as_missing() -> None:
    client = FakeS3Client(bucket_exists=True, cors_error_code="AccessDenied")

    with pytest.raises(ClientError):
        s3_init.ensure_cors_rule(client, BUCKET, RULE)
    assert client.applied_cors == []


def test_missing_setting_stops_the_script(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("S3_BUCKET", raising=False)

    with pytest.raises(SystemExit, match="S3_BUCKET is required"):
        s3_init.required_setting("S3_BUCKET")


def test_test_bucket_is_provisioned_after_the_development_bucket(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("S3_BUCKET", "synthetic-dev")
    monkeypatch.setenv("S3_TEST_BUCKET", " synthetic-test ")

    assert s3_init.buckets_to_provision() == ["synthetic-dev", "synthetic-test"]


@pytest.mark.parametrize("test_bucket", ["", "synthetic-dev"])
def test_missing_or_same_test_bucket_provisions_only_the_development_bucket(
    monkeypatch: pytest.MonkeyPatch, test_bucket: str
) -> None:
    monkeypatch.setenv("S3_BUCKET", "synthetic-dev")
    monkeypatch.setenv("S3_TEST_BUCKET", test_bucket)

    assert s3_init.buckets_to_provision() == ["synthetic-dev"]


def test_allowed_origins_are_split_and_trimmed() -> None:
    assert s3_init.parse_allowed_origins(" http://a.example ,http://b.example,") == [
        "http://a.example",
        "http://b.example",
    ]


def test_origins_holding_only_separators_stop_the_script() -> None:
    with pytest.raises(SystemExit, match="at least one origin"):
        s3_init.parse_allowed_origins(" , ,")


class PolicyClient:
    def __init__(self, policy: str | None) -> None:
        self.policy = policy
        self.puts: list[str] = []

    def get_bucket_policy(self, *, Bucket: str) -> dict[str, Any]:
        if self.policy is None:
            raise client_error("NoSuchBucketPolicy", "GetBucketPolicy")
        return {"Policy": self.policy}

    def put_bucket_policy(self, *, Bucket: str, Policy: str) -> dict[str, Any]:
        self.puts.append(Policy)
        self.policy = Policy
        return {}


def test_public_policy_allows_only_get_on_the_public_prefix() -> None:
    policy = s3_init.public_read_policy(BUCKET, "public")

    (statement,) = policy["Statement"]
    assert statement["Action"] == ["s3:GetObject"]
    assert statement["Resource"] == [f"arn:aws:s3:::{BUCKET}/public/*"]


def test_missing_public_policy_is_applied_once() -> None:
    client = PolicyClient(None)

    assert s3_init.ensure_public_prefix_policy(client, BUCKET, "public") is True
    assert s3_init.ensure_public_prefix_policy(client, BUCKET, "public") is False
    assert len(client.puts) == 1


def test_policy_check_failure_other_than_missing_is_raised() -> None:
    class Denied(PolicyClient):
        def get_bucket_policy(self, *, Bucket: str) -> dict[str, Any]:
            raise client_error("AccessDenied", "GetBucketPolicy")

    with pytest.raises(ClientError):
        s3_init.ensure_public_prefix_policy(Denied(None), BUCKET, "public")
