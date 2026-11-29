"""Provision the local S3 buckets and their CORS rule for the development stack.

`S3_BUCKET` is the development bucket. `S3_TEST_BUCKET`, when set, names the bucket the storage
integration tests write to; it gets the same CORS rule.
"""

import json
import os
import sys
from typing import Any

import botocore.session
from botocore.config import Config
from botocore.exceptions import ClientError

CORS_ALLOWED_METHODS = ["GET", "HEAD", "PUT"]
CORS_ALLOWED_HEADERS = ["*"]
CORS_EXPOSED_HEADERS = ["ETag"]
CORS_MAX_AGE_SECONDS = 3600

_MISSING_BUCKET_CODES = {"404", "NoSuchBucket", "NotFound"}
_MISSING_CORS_CODES = {"NoSuchCORSConfiguration"}
_MISSING_POLICY_CODES = {"NoSuchBucketPolicy", "NoSuchPolicy"}


def required_setting(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise SystemExit(f"{name} is required")
    return value


def parse_allowed_origins(raw_origins: str) -> list[str]:
    origins = [origin.strip() for origin in raw_origins.split(",") if origin.strip()]
    if not origins:
        raise SystemExit("CORS_ALLOWED_ORIGINS must contain at least one origin")
    return origins


def cors_rule(allowed_origins: list[str]) -> dict[str, Any]:
    return {
        "AllowedOrigins": allowed_origins,
        "AllowedMethods": CORS_ALLOWED_METHODS,
        "AllowedHeaders": CORS_ALLOWED_HEADERS,
        "ExposeHeaders": CORS_EXPOSED_HEADERS,
        "MaxAgeSeconds": CORS_MAX_AGE_SECONDS,
    }


def _error_code(error: ClientError) -> str:
    return str(error.response.get("Error", {}).get("Code", ""))


def _comparable_rule(rule: dict[str, Any]) -> dict[str, Any]:
    return {
        "AllowedOrigins": sorted(rule.get("AllowedOrigins", [])),
        "AllowedMethods": sorted(rule.get("AllowedMethods", [])),
        "AllowedHeaders": sorted(rule.get("AllowedHeaders", [])),
        "ExposeHeaders": sorted(rule.get("ExposeHeaders", [])),
        "MaxAgeSeconds": rule.get("MaxAgeSeconds"),
    }


def ensure_bucket(client: Any, bucket: str) -> bool:
    try:
        client.head_bucket(Bucket=bucket)
    except ClientError as error:
        if _error_code(error) not in _MISSING_BUCKET_CODES:
            raise
    else:
        return False
    client.create_bucket(Bucket=bucket)
    return True


def ensure_cors_rule(client: Any, bucket: str, rule: dict[str, Any]) -> bool:
    try:
        current_rules = client.get_bucket_cors(Bucket=bucket).get("CORSRules", [])
    except ClientError as error:
        if _error_code(error) not in _MISSING_CORS_CODES:
            raise
        current_rules = []
    if [_comparable_rule(current) for current in current_rules] == [_comparable_rule(rule)]:
        return False
    client.put_bucket_cors(Bucket=bucket, CORSConfiguration={"CORSRules": [rule]})
    return True


def public_read_policy(bucket: str, public_prefix: str) -> dict[str, Any]:
    """Anonymous GET on the public media prefix only; every other prefix stays private."""
    return {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Sid": "PublicReadMediaPrefix",
                "Effect": "Allow",
                "Principal": "*",
                "Action": ["s3:GetObject"],
                "Resource": [f"arn:aws:s3:::{bucket}/{public_prefix}/*"],
            }
        ],
    }


def ensure_public_prefix_policy(client: Any, bucket: str, public_prefix: str) -> bool:
    policy = public_read_policy(bucket, public_prefix)
    try:
        current = json.loads(client.get_bucket_policy(Bucket=bucket)["Policy"])
    except ClientError as error:
        if _error_code(error) not in _MISSING_POLICY_CODES:
            raise
        current = None
    if current == policy:
        return False
    client.put_bucket_policy(Bucket=bucket, Policy=json.dumps(policy))
    return True


def create_client() -> Any:
    return botocore.session.get_session().create_client(
        "s3",
        endpoint_url=required_setting("S3_ENDPOINT_URL"),
        region_name=required_setting("S3_REGION"),
        aws_access_key_id=required_setting("AWS_ACCESS_KEY_ID"),
        aws_secret_access_key=required_setting("AWS_SECRET_ACCESS_KEY"),
        config=Config(
            s3={"addressing_style": "path"},
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
            retries={"max_attempts": 10, "mode": "standard"},
            connect_timeout=5,
            read_timeout=10,
        ),
    )


def buckets_to_provision() -> list[str]:
    development_bucket = required_setting("S3_BUCKET")
    test_bucket = os.environ.get("S3_TEST_BUCKET", "").strip()
    if not test_bucket or test_bucket == development_bucket:
        return [development_bucket]
    return [development_bucket, test_bucket]


def main() -> int:
    buckets = buckets_to_provision()
    rule = cors_rule(parse_allowed_origins(required_setting("CORS_ALLOWED_ORIGINS")))
    public_prefix = os.environ.get("MEDIA_PUBLIC_PREFIX", "").strip() or "public"
    client = create_client()
    for bucket in buckets:
        bucket_created = ensure_bucket(client, bucket)
        cors_applied = ensure_cors_rule(client, bucket, rule)
        policy_applied = ensure_public_prefix_policy(client, bucket, public_prefix)
        print(
            f"s3_init bucket={bucket} "
            f"bucket_state={'created' if bucket_created else 'present'} "
            f"cors_state={'applied' if cors_applied else 'present'} "
            f"public_prefix_state={'applied' if policy_applied else 'present'}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
