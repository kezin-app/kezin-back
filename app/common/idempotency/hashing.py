import hashlib
import json
from collections.abc import Mapping
from typing import Any
from uuid import UUID


def _canonical_json(value: Any) -> bytes:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("ascii")


def _body_fingerprint(body: bytes) -> dict[str, Any]:
    if not body.strip():
        return {"json": None}
    try:
        return {"json": json.loads(body)}
    except ValueError:
        return {"raw_sha256": hashlib.sha256(body).hexdigest()}


def _path_parameter_text(value: Any) -> str:
    text = str(value)
    try:
        return str(UUID(text))
    except ValueError:
        return text


def compute_request_hash(body: bytes, path_params: Mapping[str, Any]) -> str:
    """SHA-256 of the canonical JSON body plus the path parameters.

    Key order and insignificant whitespace of a JSON body do not change the hash, nor does the
    textual form of a UUID path parameter. A body that is not JSON is represented by the digest
    of its bytes.
    """
    fingerprint = {
        "body": _body_fingerprint(body),
        "path_params": {name: _path_parameter_text(value) for name, value in path_params.items()},
    }
    return hashlib.sha256(_canonical_json(fingerprint)).hexdigest()
