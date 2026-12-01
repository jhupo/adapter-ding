"""NoneBot events constructed from DingTalk Stream callbacks."""

from typing import Any

from pydantic import Field, SecretStr

from nonebot.adapters import Event as BaseEvent

from .message import Message
from .models.card import A2UIEvent, CardAction, CardCallback
from .models.payload import FrameType, StreamFrame, StreamTopic
from .models.robot import Conversation, RobotCallback, Sender


class Event(BaseEvent):
    self_id: str

    def get_event_name(self) -> str:
        return self.get_type()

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
        return (
            f"{self.get_event_name()} from {self.sender.id} in {self.conversation.id}"
        )


class MessageEvent(ConversationEvent):
    msg_id: str
    msgtype: str
    message: Message
    mentioned: bool
    session_webhook: SecretStr | None = Field(exclude=True, repr=False)
    expires_at: int | None

    def get_type(self) -> str:
        return "message"

    def get_event_name(self) -> str:
        return f"message.{self.conversation.kind}.{self.msgtype}"

    def get_message(self) -> Message:
        return self.message

    def is_tome(self) -> bool:
        return self.mentioned or self.conversation.kind == "private"


class PrivateMessageEvent(MessageEvent):
    """Direct message to the robot."""


class GroupMessageEvent(MessageEvent):
    """Message sent in a group conversation."""


class NoticeEvent(Event):
    def get_type(self) -> str:
        return "notice"


class SubscriptionEvent(NoticeEvent):
    event_type: str = Field(min_length=1)
    event_id: str = Field(min_length=1)
    corp_id: str | None
    born_time: int | None
    data: dict[str, Any] = Field(repr=False)

    def get_event_name(self) -> str:
        return f"notice.{self.event_type}"


class CardCallbackEvent(ConversationEvent, NoticeEvent):
    event_id: str | None = None
    out_track_id: str
    action_ids: list[str]
    params: dict[str, Any]
    content: dict[str, Any] = Field(repr=False)

    action_name: str | None
    context: dict[str, Any] = Field(repr=False)

    def get_event_name(self) -> str:
        return "notice.card_callback"

    def is_tome(self) -> bool:
        return True


def parse_event(frame: StreamFrame, self_id: str) -> Event | None:
    if frame.type == FrameType.EVENT:
        return SubscriptionEvent(
            self_id=self_id,
            event_type=frame.headers.get("eventType"),
            event_id=frame.headers.get("eventId"),
            corp_id=frame.headers.get("eventCorpId"),
            born_time=frame.headers.get("eventBornTime"),
            data=frame.data,
        )
    if frame.type != FrameType.CALLBACK:
        return None
    if frame.topic == StreamTopic.BOT_MESSAGE:
        raw = RobotCallback.model_validate(frame.data)
        kind, cls = {
            "1": ("private", PrivateMessageEvent),
            "2": ("group", GroupMessageEvent),
        }.get(raw.conversation_type, ("unknown", MessageEvent))
        return cls(
            self_id=self_id,
            sender=raw.sender(),
            conversation=Conversation(
                kind=kind, id=raw.conversation_id, name=raw.conversation_title
            ),
            msg_id=raw.msg_id,
            msgtype=raw.msgtype,
            message=Message.from_callback(raw),
            mentioned=raw.mentioned
            or bool(
                raw.chatbot_user_id
                and any(user.id == raw.chatbot_user_id for user in raw.mentions)
            ),
            session_webhook=raw.webhook,
            expires_at=raw.expires_at,
        )
    if frame.topic == StreamTopic.CARD_CALLBACK:
        card = CardCallback.model_validate(frame.data)
        private = CardAction.model_validate(card.content.get("cardPrivateData", {}))
        envelope = card.content.get("a2uiEvent", {})
        a2ui = (
            A2UIEvent.model_validate_json(envelope)
            if isinstance(envelope, str)
            else A2UIEvent.model_validate(envelope)
        )
        return CardCallbackEvent(
            self_id=self_id,
            event_id=card.content.get("eventId"),
            sender=Sender(id=card.user_id),
            conversation=card.conversation(),
            out_track_id=card.out_track_id,
            action_ids=private.action_ids,
            params=private.params,
            content=card.content,
            action_name=a2ui.action.name,
            context=a2ui.action.context,
        )
    return None
