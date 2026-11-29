"""The contract's `GeoPoint` and `Address` (components/common.yaml), embedded by any module.

Created by geo (story 7-1); events and places reuse them.
"""

from pydantic import BaseModel, ConfigDict, Field


class GeoPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lat: float = Field(..., ge=-90, le=90)
    lng: float = Field(..., ge=-180, le=180)


class Address(BaseModel):
    """A human-readable address with its map point (BRQ-04 §4.7, BRQ-14 S3)."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(..., min_length=3, max_length=300)
    point: GeoPoint
