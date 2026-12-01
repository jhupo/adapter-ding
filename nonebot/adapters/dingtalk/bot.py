"""NoneBot representation of a single DingTalk Stream robot."""

import asyncio
import time
from typing import TYPE_CHECKING, Any
from typing_extensions import override

from nonebot.adapters import Bot as BaseBot
from nonebot.adapters import Event, Message, MessageSegment, MessageTemplate

from .config import BotInfo
from .event import MessageEvent
from .exception import StreamProtocolError
from .message import Card

if TYPE_CHECKING:
    from .adapter import Adapter


class Bot(BaseBot):
    adapter: "Adapter"

    def __init__(self, adapter: "Adapter", config: BotInfo) -> None:
        super().__init__(adapter, config.client_id)
        self.info = config
        self._token: str | None = None
        self._token_expires = 0.0
        self._token_lock = asyncio.Lock()

    async def access_token(self) -> str:
        async with self._token_lock:
            if self._token is None or time.monotonic() >= self._token_expires:
                receipt = await self.adapter.request_json(
                    "/v1.0/oauth2/accessToken",
                    {
                        "appKey": self.self_id,
                        "appSecret": self.info.client_secret.get_secret_value(),
                    },
                )
                if (
                    not isinstance(receipt.get("accessToken"), str)
                    or not receipt["accessToken"]
                    or not isinstance(receipt.get("expireIn"), int)
                ):
                    raise StreamProtocolError("Invalid DingTalk access token response.")
                self._token = receipt["accessToken"]
                self._token_expires = time.monotonic() + max(
                    0, receipt["expireIn"] - 60
                )
            return self._token

    @override
    async def send(
        self,
        event: Event,
        message: str | Message | MessageSegment | MessageTemplate,
        **kwargs: Any,
    ) -> Any:
        """Reply to the conversation that produced the event."""
        if kwargs:
            raise TypeError(f"Unsupported DingTalk send options: {', '.join(kwargs)}")
        if not isinstance(event, MessageEvent):
            raise ValueError(
                "This event has no session webhook or message reply target."
            )
        if event.self_id != self.self_id:
            raise ValueError("Event belongs to a different bot.")
        if isinstance(message, MessageTemplate):
            message = message.format()
        if isinstance(message, MessageSegment):
            message = message.get_message_class()(message)
        if isinstance(message, Message) and any(isinstance(s, Card) for s in message):
            if len(message) != 1:
                raise ValueError("Send each card as a separate message.")
            if event.conversation.kind == "group" and event.conversation.id:
                target = f"im_group.{event.conversation.id}"
            elif event.conversation.kind == "private" and event.sender.staff_id:
                target = f"im_robot.{event.sender.staff_id}"
            else:
                raise ValueError(
                    "Card delivery requires a group ID or private staff ID."
                )
            return await self.call_api("send_card", target=target, **message[0].data)
        if not event.session_webhook:
            raise ValueError("This event has no session webhook for a reply.")
        if event.expires_at and event.expires_at <= time.time() * 1000:
            raise ValueError("The session webhook has expired.")
        if isinstance(message, Message) and any(not seg.is_text() for seg in message):
            raise ValueError("Session replies currently support text messages only.")
        content = str(message)
        if not content:
            raise ValueError("Cannot send an empty text reply.")
        return await self.call_api(
            "send", webhook=event.session_webhook.get_secret_value(), content=content
        )
