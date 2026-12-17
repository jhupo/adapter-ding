"""Incoming template card callbacks."""

from typing import Any

from pydantic import BaseModel, Field, Json

from .robot import Conversation


class CardPrivateData(BaseModel):
    """Private action data from a card callback."""

    action_ids: list[str] = Field(default_factory=list, alias="actionIds")
    params: dict[str, Any] | Json[dict[str, Any]] = Field(default_factory=dict)


class TemplateCardCallback(BaseModel):
    """A template card callback payload."""

    out_track_id: str = Field(alias="outTrackId")
    corp_id: str | None = Field(None, alias="corpId")
    user_id: str | None = Field(None, alias="userId")
    open_space_id: str = Field("", alias="openSpaceId")
    space_type: str = Field("", alias="spaceType")
    space_id: str | None = Field(None, alias="spaceId")
    content: dict[str, Any] | Json[dict[str, Any]] = Field(default_factory=dict, repr=False)

    def to_conversation(self) -> Conversation:
        space, identifier = self.space_type, self.space_id
        if self.open_space_id.startswith("dtv1.card//"):
            kind, sep, value = self.open_space_id.removeprefix("dtv1.card//").partition(".")
            if sep and value:
                space, identifier = kind, value
        kind = {
            "im_group": "group",
            "im_robot": "private",
            "im_single": "private",
        }.get(space.lower(), "unknown")
        return Conversation(kind=kind, id=identifier)
