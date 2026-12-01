"""DingTalk interactive card callback."""

from typing import Any

from pydantic import BaseModel, Field, Json

from .robot import Conversation


class CardAction(BaseModel):
    action_ids: list[str] = Field(default_factory=list, alias="actionIds")
    params: dict[str, Any] = Field(default_factory=dict)


class A2UIAction(BaseModel):
    name: str | None = None
    context: dict[str, Any] | Json[dict[str, Any]] = Field(default_factory=dict)


class A2UIEvent(BaseModel):
    action: A2UIAction | Json[A2UIAction] = Field(default_factory=A2UIAction)


class CardCallback(BaseModel):
    out_track_id: str = Field(alias="outTrackId", default="")
    user_id: str | None = Field(None, alias="userId")
    open_space: str = Field("", alias="openSpaceId")
    space_type: str = Field("", alias="spaceType")
    space_id: str | None = Field(None, alias="spaceId")
    content: dict[str, Any] | Json[dict[str, Any]] = Field(
        default_factory=dict, repr=False
    )

    def conversation(self) -> Conversation:
        space, identifier = self.space_type, self.space_id
        if self.open_space.startswith("dtv1.card//"):
            kind, sep, value = self.open_space.removeprefix("dtv1.card//").partition(
                "."
            )
            if sep and value:
                space, identifier = kind, value
        kind = {"im_group": "group", "im_robot": "private"}.get(
            space.lower(), "unknown"
        )
        return Conversation(kind=kind, id=identifier)
