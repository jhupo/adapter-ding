"""Convert Stream callbacks into NoneBot events."""

from typing import Any, ClassVar

from pydantic import Field, SecretStr

from nonebot.adapters import Event as BaseEvent

from .internal.protocol import FrameType, StreamFrame, StreamTopic
from .message import Message
from .models.card import CardPrivateData, TemplateCardCallback
from .models.robot import Conversation, RobotMessageCallback, Sender


class Event(BaseEvent):
    self_id: str

    TYPE: ClassVar[str] = "event"
    EVENT_NAME: ClassVar[str | None] = None

    def get_type(self) -> str:
        return self.TYPE

    def get_event_name(self) -> str:
        return self.EVENT_NAME or self.get_type()

    def get_user_id(self) -> str:
        raise ValueError("This event has no sender ID.")

    def get_session_id(self) -> str:
        raise ValueError("This event has no session ID.")

    def get_event_description(self) -> str:
        return self.get_event_name()

    def get_message(self) -> Message:
        raise ValueError("This event has no message.")

    def is_tome(self) -> bool:
        return False


class ConversationEvent(Event):
    sender: Sender
    conversation: Conversation

    def get_user_id(self) -> str:
        if not self.sender.id:
            raise ValueError("Event has no sender ID.")
        return self.sender.id

    def get_session_id(self) -> str:
        if self.conversation.kind == "private":
            return f"private_{self.get_user_id()}"
        if not self.conversation.id:
            raise ValueError("Event has no session ID.")
        return f"{self.conversation.kind}_{self.conversation.id}_{self.get_user_id()}"

    def get_event_description(self) -> str:
        return f"{self.get_event_name()} from {self.sender.id} in {self.conversation.id}"


class MessageEvent(ConversationEvent):
    TYPE: ClassVar[str] = "message"

    msg_id: str
    msgtype: str
    message: Message
    mentioned: bool
    session_webhook: SecretStr | None = Field(exclude=True, repr=False)
    expires_at: int | None
    create_at: int | None = None
    robot_code: str | None = None
    sender_platform: str | None = None
    is_overflow: bool = False
    error_message: str | None = None

    def get_event_name(self) -> str:
        return f"message.{self.conversation.kind}.{self.msgtype}"

    def get_message(self) -> Message:
        return self.message

    def is_tome(self) -> bool:
        return self.mentioned or self.conversation.kind == "private"


class PrivateMessageEvent(MessageEvent):
    """A private message to the bot."""


class GroupMessageEvent(MessageEvent):
    """A group message."""


class NoticeEvent(Event):
    TYPE: ClassVar[str] = "notice"


class SubscriptionEvent(NoticeEvent):
    event_type: str = ""
    event_id: str = ""
    corp_id: str | None
    born_time: int | None
    data: dict[str, Any] = Field(repr=False)

    def get_event_name(self) -> str:
        return f"notice.{self.EVENT_NAME or self.event_type}"


class CardCallbackEvent(ConversationEvent, NoticeEvent):
    """A template card button click or form submission."""

    EVENT_NAME: ClassVar[str] = "notice.card_callback"

    out_track_id: str
    corp_id: str | None = None
    action_ids: list[str] = Field(default_factory=list)
    params: dict[str, Any] = Field(default_factory=dict)
    content: dict[str, Any] = Field(repr=False)

    def is_tome(self) -> bool:
        return True


def _parse_message_event(frame: StreamFrame, self_id: str) -> MessageEvent:
    raw = RobotMessageCallback.model_validate(frame.data)
    kind, cls = {
        "1": ("private", PrivateMessageEvent),
        "2": ("group", GroupMessageEvent),
    }.get(raw.conversation_type, ("unknown", MessageEvent))
    return cls(
        self_id=self_id,
        sender=raw.to_sender(),
        conversation=Conversation(kind=kind, id=raw.conversation_id, name=raw.conversation_title),
        msg_id=raw.msg_id,
        msgtype=raw.msgtype,
        message=Message.from_callback(raw),
        mentioned=raw.mentioned
        or bool(raw.chatbot_user_id and any(user.id == raw.chatbot_user_id for user in raw.mentions)),
        session_webhook=raw.webhook,
        expires_at=raw.expires_at,
        create_at=raw.create_at,
        robot_code=raw.robot_code,
        sender_platform=raw.sender_platform,
        is_overflow=raw.is_overflow,
        error_message=raw.error_message,
    )


def _parse_card_callback_event(frame: StreamFrame, self_id: str) -> CardCallbackEvent:
    card = TemplateCardCallback.model_validate(frame.data)
    private = CardPrivateData.model_validate(card.content.get("cardPrivateData", {}))
    return CardCallbackEvent(
        self_id=self_id,
        sender=Sender(id=card.user_id),
        conversation=card.to_conversation(),
        out_track_id=card.out_track_id,
        corp_id=card.corp_id,
        action_ids=private.action_ids,
        params=private.params,
        content=card.content,
    )


def _parse_subscription_event(frame: StreamFrame, self_id: str) -> SubscriptionEvent:
    from .events import SUBSCRIPTION_EVENTS

    headers = frame.headers
    # Route by header event type only.
    event_type = headers.event_type or ""
    cls = SUBSCRIPTION_EVENTS.get(event_type, SubscriptionEvent)
    data = frame.data or {}
    # Envelope fields take precedence over business data.
    payload: dict[str, Any] = {
        **data,
        "self_id": self_id,
        "event_type": event_type,
        "event_id": headers.event_id or "",
        "corp_id": headers.event_corp_id,
        "born_time": headers.event_born_time,
        "data": data,
    }
    return cls.model_validate(payload)


def parse_event(frame: StreamFrame, self_id: str) -> Event | None:
    if frame.type == FrameType.EVENT:
        return _parse_subscription_event(frame, self_id)
    if frame.type != FrameType.CALLBACK:
        return None
    if frame.topic == StreamTopic.BOT_MESSAGE:
        return _parse_message_event(frame, self_id)
    if frame.topic == StreamTopic.CARD_CALLBACK:
        return _parse_card_callback_event(frame, self_id)
    return None
