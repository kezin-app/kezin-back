"""The contract's `PersonRef` and `MediaImage` (components/common.yaml), embedded by any module.

Built from the `PersonReader` value (`app/common/contracts/people.py`). A deleted account
(`is_deleted`) shows the localized "Deleted user" name and no avatar (BRQ-02 R1, S5).
"""

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.common.contracts.media import MediaImageValue
from app.common.contracts.people import PersonRefValue
from app.common.localization.service import translate


class MediaImage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_id: UUID
    url: str = Field(..., json_schema_extra={"format": "uri"})
    alt_text: str | None = Field(..., max_length=120)
    width: int
    height: int

    @classmethod
    def from_value(cls, value: MediaImageValue) -> MediaImage:
        return cls(
            media_id=value.media_id,
            url=value.url,
            alt_text=value.alt_text,
            width=value.width,
            height=value.height,
        )


class PersonRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: UUID
    display_name: str = Field(..., min_length=1, max_length=40)
    avatar: MediaImage | None
    is_deleted: bool

    @classmethod
    def from_value(cls, value: PersonRefValue) -> PersonRef:
        if value.is_deleted:
            return cls(
                user_id=value.user_id,
                display_name=translate("deleted_user"),
                avatar=None,
                is_deleted=True,
            )
        return cls(
            user_id=value.user_id,
            display_name=value.display_name,
            avatar=MediaImage.from_value(value.avatar) if value.avatar is not None else None,
            is_deleted=False,
        )
