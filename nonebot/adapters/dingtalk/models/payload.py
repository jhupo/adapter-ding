"""Wire models for Stream subscription, delivery, and acknowledgement."""

from dataclasses import dataclass
from enum import StrEnum
from importlib.metadata import PackageNotFoundError, version
import json
from typing import Any

from nonebot.drivers import URL

from nonebot.adapters.dingtalk.config import BotInfo
from nonebot.adapters.dingtalk.exception import StreamProtocolError


class FrameType(StrEnum):
    """DingTalk Stream WebSocket frame types."""

    SYSTEM = "SYSTEM"
    CALLBACK = "CALLBACK"
    EVENT = "EVENT"


class StreamTopic(StrEnum):
    """Standard DingTalk Stream subscription topics."""

    PING = "ping"
    DISCONNECT = "disconnect"
    BOT_MESSAGE = "/v1.0/im/bot/messages/get"
    CARD_CALLBACK = "/v1.0/card/instances/callback"


OPEN_CONNECTION_PATH = "/v1.0/gateway/connections/open"
try:
    _PACKAGE_VERSION = version("nonebot-adapter-dingtalk")
except PackageNotFoundError:
    _PACKAGE_VERSION = "0.0.0"
DEFAULT_STREAM_UA = f"nonebot-adapter-dingtalk/{_PACKAGE_VERSION}"


@dataclass(slots=True, kw_only=True, frozen=True)
class StreamFrame:
    """Decoded inbound DingTalk Stream WebSocket frame."""

    type: str
    topic: str
    message_id: str
    headers: dict[str, Any]
    data: dict[str, Any] | None
    raw_data: str

    @property
    def dedupe_key(self) -> str | None:
        event_id = self.message_id
        if self.type == FrameType.EVENT:
            return (
                f"EVENT:{self.headers['eventId']}"
                if self.headers.get("eventId")
                else None
            )
        if self.topic == StreamTopic.BOT_MESSAGE and self.data:
            event_id = self.data.get("msgId") or event_id
        return f"{self.topic}:{event_id}" if event_id else None

    def ack(self, *, retry: bool = False) -> str:
        if self.type == FrameType.EVENT:
            status = "LATER" if retry else "SUCCESS"
            data = json.dumps({"status": status, "message": status.lower()})
        elif self.type == FrameType.SYSTEM and self.topic == StreamTopic.PING:
            data = self.raw_data
        elif self.topic == StreamTopic.CARD_CALLBACK:
            data = "{}"
        else:
            data = json.dumps({"response": None})
        return json.dumps(
            {
                "code": 500 if retry else 200,
                "headers": {
                    "contentType": "application/json",
                    "messageId": self.message_id,
                },
                "message": "later" if retry else "OK",
                "data": data,
            },
            ensure_ascii=False,
        )


class StreamProtocol:
    """Encode a bot's handshake and decode incoming frames and callback events."""

    def __init__(self, bot: BotInfo) -> None:
        self.bot = bot

    def handshake(self) -> dict[str, Any]:
        return {
            "clientId": self.bot.client_id,
            "clientSecret": self.bot.client_secret.get_secret_value(),
            "subscriptions": [
                {"type": FrameType.CALLBACK, "topic": StreamTopic.BOT_MESSAGE},
                {"type": FrameType.CALLBACK, "topic": StreamTopic.CARD_CALLBACK},
                {"type": FrameType.EVENT, "topic": "*"},
            ],
            "ua": DEFAULT_STREAM_UA,
        }

    @staticmethod
    def connection_url(raw: str | bytes) -> str:
        try:
            body = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise StreamProtocolError("Invalid JSON in Stream handshake.") from exc
        if not isinstance(body, dict):
            raise StreamProtocolError("Stream handshake response is not a JSON object.")
        endpoint, ticket = body.get("endpoint"), body.get("ticket")
        if not isinstance(endpoint, str) or not isinstance(ticket, str) or not ticket:
            raise StreamProtocolError("Stream handshake missing endpoint or ticket.")
        uri = URL(endpoint)
        if uri.scheme != "wss" or not uri.host or uri.user or uri.password:
            raise StreamProtocolError(
                f"Unsafe or invalid Stream WSS endpoint: {endpoint!r}"
            )
        return str(uri.update_query(ticket=ticket))

    @staticmethod
    def decode(raw: str | bytes) -> StreamFrame:
        """Parse a raw WebSocket text/bytes message into a StreamFrame."""
        try:
            payload = json.loads(raw)
        except (ValueError, RecursionError) as exc:
            raise StreamProtocolError("Invalid Stream JSON frame.") from exc

        if not isinstance(payload, dict):
            raise StreamProtocolError("Stream frame root must be a JSON object.")

        headers = payload.get("headers")
        if not isinstance(headers, dict):
            headers = {}
        message_id = headers.get("messageId")

        raw_data_field: Any = payload.get("data", "")
        if isinstance(raw_data_field, dict):
            parsed_data = raw_data_field
            raw_data_str = json.dumps(raw_data_field, ensure_ascii=False)
        elif isinstance(raw_data_field, str):
            raw_data_str = raw_data_field
            if raw_data_field.strip():
                try:
                    loaded = json.loads(raw_data_field)
                    parsed_data = loaded if isinstance(loaded, dict) else None
                except (ValueError, RecursionError):
                    parsed_data = None
            else:
                parsed_data = None
        else:
            parsed_data = None
            raw_data_str = ""

        return StreamFrame(
            type=str(payload.get("type", "")),
            topic=str(headers.get("topic", "")),
            message_id=message_id if isinstance(message_id, str) else "",
            headers=headers,
            data=parsed_data,
            raw_data=raw_data_str,
        )
