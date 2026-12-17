"""Opt in to DingTalk Stream event notifications."""

from typing import Annotated, Any, Literal

from nonebot.plugin import PluginMetadata
from pydantic import BaseModel, ConfigDict, Field

from nonebot import get_adapter, get_plugin_config
from nonebot.adapters.dingtalk import Adapter, NoticeEvent
from nonebot.adapters.dingtalk.internal.protocol import StreamFrame


class SubscriptionEvent(NoticeEvent):
    model_config = ConfigDict(extra="ignore")

    event_type: str
    event_id: str = ""
    corp_id: str | None
    born_time: int | None
    data: dict[str, Any] = Field(repr=False)

    def get_event_name(self) -> str:
        return f"notice.{self.event_type}"


class RobotMessageStatusEvent(SubscriptionEvent):
    """Robot message recalls and read receipts."""

    union_id: str | None = Field(None, alias="unionId")
    operate_time: str | int | None = Field(None, alias="operatTime")
    robot_code: str | None = Field(None, alias="robotCode")
    open_conversation_id: str | None = Field(None, alias="openConversationId")
    user_id: str | None = Field(None, alias="userId")
    process_query_key: str | None = Field(None, alias="processQueryKey")


class RobotMessageRecallEvent(RobotMessageStatusEvent):
    event_type: Literal["robot_msg_recall"]


class RobotMessageReadEvent(RobotMessageStatusEvent):
    event_type: Literal["robot_msg_read"]


_EVENTS = {"robot_msg_read": RobotMessageReadEvent, "robot_msg_recall": RobotMessageRecallEvent}


class Config(BaseModel):
    dingtalk_event_subscriptions: frozenset[Annotated[str, Field(pattern=r"^[^\s*?\[\]]+$")]] = Field(
        default=frozenset(_EVENTS), min_length=1
    )


def parse_subscription(frame: StreamFrame, self_id: str) -> SubscriptionEvent | None:
    headers = frame.headers
    name = headers.event_type
    if name not in _subscriptions:
        return None
    data = frame.data or {}
    return _EVENTS.get(name, SubscriptionEvent).model_validate(
        {
            **data,
            "self_id": self_id,
            "event_type": name,
            "event_id": headers.event_id or "",
            "corp_id": headers.event_corp_id,
            "born_time": headers.event_born_time,
            "data": data,
        }
    )


_adapter = get_adapter(Adapter)
_subscriptions = get_plugin_config(Config).dingtalk_event_subscriptions
__plugin_meta__ = PluginMetadata(
    name=_adapter.messages["plugin_name"],
    description=_adapter.messages["plugin_description"],
    usage=_adapter.messages["plugin_usage"],
    config=Config,
    supported_adapters={"~dingtalk"},
)
_adapter.subscription_parser = parse_subscription
