"""新版卡片平台模板卡片回调。"""

import json
from typing import Any

from pydantic import BaseModel, Field, field_validator

from .robot import Conversation


class CardPrivateData(BaseModel):
    """回调 content 中的 cardPrivateData。"""

    action_ids: list[str] = Field(default_factory=list, alias="actionIds")
    params: dict[str, Any] = Field(default_factory=dict)

    @field_validator("params", mode="before")
    @classmethod
    def _parse_params(cls, value: Any) -> Any:
        return _load_object(value)


class TemplateCardCallback(BaseModel):
    """`/v1.0/card/instances/callback` 回调体。"""

    out_track_id: str = Field(alias="outTrackId")
    corp_id: str | None = Field(None, alias="corpId")
    user_id: str | None = Field(None, alias="userId")
    open_space_id: str = Field("", alias="openSpaceId")
    space_type: str = Field("", alias="spaceType")
    space_id: str | None = Field(None, alias="spaceId")
    content: dict[str, Any] = Field(default_factory=dict, repr=False)

    @field_validator("content", mode="before")
    @classmethod
    def _parse_content(cls, value: Any) -> Any:
        return _load_object(value)

    def conversation(self) -> Conversation:
        space, identifier = self.space_type, self.space_id
        if self.open_space_id.startswith("dtv1.card//"):
            kind, sep, value = self.open_space_id.removeprefix(
                "dtv1.card//"
            ).partition(".")
            if sep and value:
                space, identifier = kind, value
        kind = {
            "im_group": "group",
            "im_robot": "private",
            "im_single": "private",
        }.get(space.lower(), "unknown")
        return Conversation(kind=kind, id=identifier)


def _load_object(value: Any) -> dict[str, Any]:
    if isinstance(value, str):
        if not value.strip():
            return {}
        try:
            loaded = json.loads(value)
        except (ValueError, RecursionError):
            return {}
        return loaded if isinstance(loaded, dict) else {}
    return value if isinstance(value, dict) else {}
