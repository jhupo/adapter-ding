"""DingTalk Stream wire format and handshake helpers without I/O."""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from importlib.metadata import PackageNotFoundError, version
import json
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator
from yarl import URL

from nonebot.adapters.dingtalk.exception import DingTalkProtocolError

SPEC_VERSION = "1.0"
OPEN_CONNECTION_PATH = "/v1.0/gateway/connections/open"

try:
    _PACKAGE_VERSION = version("nonebot-adapter-dingtalk")
except PackageNotFoundError:
    _PACKAGE_VERSION = "0.0.0"
DEFAULT_STREAM_UA = f"nonebot-adapter-dingtalk/{_PACKAGE_VERSION}"


class FrameType(StrEnum):
    """Stream frame types."""

    SYSTEM = "SYSTEM"
    CALLBACK = "CALLBACK"
    EVENT = "EVENT"


class StreamTopic(StrEnum):
    """Topics handled by the adapter."""

    PING = "ping"
    DISCONNECT = "disconnect"
    BOT_MESSAGE = "/v1.0/im/bot/messages/get"
    CARD_CALLBACK = "/v1.0/card/instances/callback"


class StreamHeaders(BaseModel):
    """Incoming Stream headers."""

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    topic: str = ""
    content_type: str = Field("", alias="contentType")
    message_id: str = Field("", alias="messageId")
    app_id: str | None = Field(None, alias="appId")
    connection_id: str | None = Field(None, alias="connectionId")
    event_id: str | None = Field(None, alias="eventId")
    event_type: str | None = Field(None, alias="eventType")
    event_born_time: int | None = Field(None, alias="eventBornTime")
    event_corp_id: str | None = Field(None, alias="eventCorpId")

    @field_validator("topic", "content_type", "message_id", mode="before")
    @classmethod
    def _normalize_null_header(cls, value: Any) -> Any:
        return "" if value is None else value


@dataclass(slots=True, kw_only=True, frozen=True)
class StreamFrame:
    """A decoded inbound Stream frame."""

    type: str
    topic: str
    message_id: str
    headers: StreamHeaders
    data: dict[str, Any] | None
    raw_data: str
    spec_version: str

    @property
    def dedupe_key(self) -> str | None:
        """Build an idempotency key without parsing a NoneBot event."""
        if self.type == FrameType.EVENT:
            if self.headers.event_id:
                return f"EVENT:{self.headers.event_id}"
            return f"{self.topic}:{self.message_id}" if self.message_id else None
        if self.topic == StreamTopic.CARD_CALLBACK:
            out_track_id = (self.data or {}).get("outTrackId")
            if self.message_id and isinstance(out_track_id, str) and out_track_id:
                return f"{self.topic}:{self.message_id}:{out_track_id}"
            return f"{self.topic}:{self.message_id}" if self.message_id else None
        msg_id = (self.data or {}).get("msgId") or self.message_id
        return f"{self.topic}:{msg_id}" if msg_id else None

    def build_ack(self, *, code: int = 200, status: str | None = None) -> str:
        """Echo ping data, confirm events and acknowledge callbacks without inline updates."""
        if self.type == FrameType.SYSTEM and self.topic == StreamTopic.PING:
            data = self.raw_data
        elif self.type == FrameType.EVENT:
            data = json.dumps({"status": status or "SUCCESS"}, ensure_ascii=False)
        else:
            data = "{}"
        return json.dumps(
            {
                "code": code,
                "headers": {
                    "contentType": "application/json",
                    "messageId": self.message_id,
                },
                "message": "OK" if code == 200 else "Not Found",
                "data": data,
            },
            ensure_ascii=False,
        )


def build_handshake_payload(
    client_id: str,
    client_secret: str,
    subscriptions: Sequence[dict[str, str]],
    *,
    local_ip: str | None = None,
) -> dict[str, Any]:
    """Build the Stream handshake request body."""
    body: dict[str, Any] = {
        "clientId": client_id,
        "clientSecret": client_secret,
        "subscriptions": [dict(item) for item in subscriptions],
        "ua": DEFAULT_STREAM_UA,
    }
    if local_ip:
        body["localIp"] = local_ip
    return body


def parse_connection_url(raw: str | bytes) -> str:
    """Validate the handshake response and attach the single-use ticket."""
    try:
        body = json.loads(raw)
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise DingTalkProtocolError("Invalid JSON in Stream handshake.") from exc
    if not isinstance(body, dict):
        raise DingTalkProtocolError("Stream handshake response is not a JSON object.")
    endpoint, ticket = body.get("endpoint"), body.get("ticket")
    if not isinstance(endpoint, str) or not isinstance(ticket, str) or not ticket:
        raise DingTalkProtocolError("Stream handshake missing endpoint or ticket.")
    uri = URL(endpoint)
    if uri.scheme != "wss" or not uri.host or uri.user or uri.password:
        raise DingTalkProtocolError(f"Unsafe or invalid Stream WSS endpoint: {endpoint!r}")
    return str(uri.update_query(ticket=ticket))


def decode_frame(raw: str | bytes) -> StreamFrame:
    """Decode a text or binary WebSocket frame."""
    try:
        payload = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise DingTalkProtocolError("Invalid Stream JSON frame.") from exc
    if not isinstance(payload, dict):
        raise DingTalkProtocolError("Stream frame root must be a JSON object.")

    spec_version = payload.get("specVersion")
    if spec_version != SPEC_VERSION:
        raise DingTalkProtocolError(f"Unsupported Stream specVersion: {spec_version!r}")

    raw_headers = payload.get("headers")
    if not isinstance(raw_headers, dict):
        raise DingTalkProtocolError("Stream frame headers must be a JSON object.")
    try:
        headers = StreamHeaders.model_validate(raw_headers)
    except ValueError as exc:
        raise DingTalkProtocolError("Invalid Stream frame headers.") from exc

    raw_data_field: Any = payload.get("data", "")
    if isinstance(raw_data_field, dict):
        parsed_data: dict[str, Any] | None = raw_data_field
        raw_data = json.dumps(raw_data_field, ensure_ascii=False)
    elif isinstance(raw_data_field, str):
        raw_data = raw_data_field
        parsed_data = None
        if raw_data_field.strip():
            try:
                loaded = json.loads(raw_data_field)
            except (ValueError, RecursionError):
                loaded = None
            parsed_data = loaded if isinstance(loaded, dict) else None
    else:
        parsed_data = None
        raw_data = ""

    return StreamFrame(
        type=str(payload.get("type", "")),
        topic=headers.topic,
        message_id=headers.message_id,
        headers=headers,
        data=parsed_data,
        raw_data=raw_data,
        spec_version=spec_version,
    )
