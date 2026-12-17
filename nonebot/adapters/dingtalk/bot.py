"""Typed DingTalk APIs and event replies."""

from collections.abc import Sequence
from pathlib import Path
import time
from typing import TYPE_CHECKING, Any, Literal
from typing_extensions import override

import anyio

from nonebot.adapters import Bot as BaseBot
from nonebot.adapters import Event, MessageTemplate
from nonebot.adapters import Message as BaseMessage
from nonebot.adapters import MessageSegment as BaseMessageSegment

from .config import BotConfig
from .event import MessageEvent
from .internal.endpoints.auth import fetch_access_token
from .internal.reply import build_reply_payload, send_standalone
from .media import DEFAULT_CHUNK_SIZE, MediaType, read_upload_file
from .message import (
    At,
    Attachment,
    Message,
    MessageSegment,
    TemplateCard,
)

if TYPE_CHECKING:
    from .adapter import Adapter

_TOKEN_SAFETY_MARGIN = 60.0


class Bot(BaseBot):
    adapter: "Adapter"

    def __init__(self, adapter: "Adapter", bot_config: BotConfig) -> None:
        super().__init__(adapter, bot_config.client_id)
        self.bot_config = bot_config
        self._token: str | None = None
        self._token_expires = 0.0
        self._token_lock = anyio.Lock()

    async def get_access_token(self) -> str:
        async with self._token_lock:
            if self._token is None or time.monotonic() >= self._token_expires:
                token, expire_in = await fetch_access_token(
                    self.adapter,
                    self.self_id,
                    self.bot_config.client_secret.get_secret_value(),
                )
                self._token = token
                self._token_expires = time.monotonic() + max(0, expire_in - _TOKEN_SAFETY_MARGIN)
            return self._token

    async def send_group_message(
        self, group_id: str, message: str | Message | MessageSegment, *, cool_app_code: str | None = None
    ) -> dict[str, Any]:
        """Send one proactive message to a group."""
        return await self.call_api("send_message", group_id=group_id, message=message, cool_app_code=cool_app_code)

    async def send_private_message(
        self, user_ids: Sequence[str], message: str | Message | MessageSegment
    ) -> dict[str, Any]:
        """Send one proactive message to 1-20 staff IDs."""
        return await self.call_api("send_message", user_ids=user_ids, message=message)

    async def query_group_message_read_status(
        self,
        open_conversation_id: str,
        process_query_key: str,
        *,
        max_results: int = 100,
        next_token: str | None = None,
    ) -> dict[str, Any]:
        """Query group message read status."""
        return await self.call_api(
            "query_group_read",
            open_conversation_id=open_conversation_id,
            process_query_key=process_query_key,
            max_results=max_results,
            next_token=next_token,
        )

    async def query_private_message_read_status(self, process_query_key: str) -> dict[str, Any]:
        """Query private message read status within 24 hours."""
        return await self.call_api("query_private_read", process_query_key=process_query_key)

    async def recall_group_messages(
        self, open_conversation_id: str, process_query_keys: Sequence[str]
    ) -> dict[str, Any]:
        """Recall up to 20 group messages."""
        return await self.call_api(
            "recall_group_messages",
            open_conversation_id=open_conversation_id,
            process_query_keys=process_query_keys,
        )

    async def recall_private_messages(self, process_query_keys: Sequence[str]) -> dict[str, Any]:
        """Recall up to 20 private messages within 24 hours."""
        return await self.call_api(
            "recall_private_messages",
            process_query_keys=process_query_keys,
        )

    async def send_ding(
        self,
        content: str,
        receiver_user_ids: Sequence[str],
        *,
        remind_type: Literal[1, 2, 3] = 1,
        call_voice: str | None = None,
    ) -> dict[str, Any]:
        """Send a DING to up to 200 app users or 20 phone recipients."""
        return await self.call_api(
            "send_ding",
            content=content,
            receiver_user_ids=receiver_user_ids,
            remind_type=remind_type,
            call_voice=call_voice,
        )

    async def recall_ding(self, open_ding_id: str) -> dict[str, Any]:
        """Recall a DING using the original robot code."""
        return await self.call_api("recall_ding", open_ding_id=open_ding_id)

    async def create_template_card(
        self,
        card_template_id: str,
        out_track_id: str,
        open_space_id: str,
        *,
        card_data: dict[str, Any] | None = None,
        private_data: dict[str, dict[str, Any]] | None = None,
        im_group_open_deliver_model: dict[str, Any] | None = None,
        im_robot_open_deliver_model: dict[str, Any] | None = None,
        user_id_type: Literal[1, 2] = 1,
    ) -> dict[str, Any]:
        """Create and deliver a template card with Stream callbacks."""
        return await self.call_api(
            "create_template_card",
            card_template_id=card_template_id,
            out_track_id=out_track_id,
            open_space_id=open_space_id,
            card_data=card_data,
            private_data=private_data,
            im_group_open_deliver_model=im_group_open_deliver_model,
            im_robot_open_deliver_model=im_robot_open_deliver_model,
            user_id_type=user_id_type,
        )

    async def update_template_card(
        self,
        out_track_id: str,
        card_data: dict[str, Any],
        *,
        private_data: dict[str, dict[str, Any]] | None = None,
        card_update_options: dict[str, bool] | None = None,
        user_id_type: Literal[1, 2] | None = None,
    ) -> dict[str, Any]:
        """Update a template card instance."""
        return await self.call_api(
            "update_template_card",
            out_track_id=out_track_id,
            card_data=card_data,
            private_data=private_data,
            card_update_options=card_update_options,
            user_id_type=user_id_type,
        )

    async def upload_media(
        self,
        data: bytes | Path,
        filename: str | None = None,
        *,
        media_type: MediaType = "file",
        content_type: str | None = None,
    ) -> str:
        """Upload a file, image, audio clip or video and return its media ID."""
        if isinstance(data, Path):
            raw = await read_upload_file(data, media_type)
            resolved_name = filename or data.name
        elif isinstance(data, bytes):
            raw = data
            resolved_name = filename or f"upload.{media_type}"
        else:
            raise TypeError("data must be bytes or Path.")
        return await self.call_api(
            "upload_media",
            data=raw,
            filename=resolved_name,
            media_type=media_type,
            content_type=content_type,
        )

    async def get_file_download_url(self, target: str | Attachment) -> str:
        """Exchange an attachment or download code for a temporary URL."""
        return await self.call_api("get_file_download_url", download_code=target)

    async def download_file(
        self,
        target: str | Attachment,
        *,
        max_bytes: int | None = None,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
    ) -> bytes:
        """Download an attachment into memory with a size limit."""
        return await self.call_api(
            "download_file",
            download_code=target,
            max_bytes=max_bytes,
            chunk_size=chunk_size,
        )

    async def download_file_to_path(
        self,
        target: str | Attachment,
        dest: Path | str,
        *,
        max_bytes: int = 0,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        filename: str | None = None,
    ) -> int:
        """Stream an attachment to disk with bounded memory."""
        return await self.call_api(
            "download_file_to_path",
            download_code=target,
            dest=dest,
            max_bytes=max_bytes,
            chunk_size=chunk_size,
            filename=filename,
        )

    @override
    async def send(
        self,
        event: Event,
        message: str | BaseMessage | BaseMessageSegment | MessageTemplate,
        *,
        at_sender: bool = False,
        **kwargs: Any,
    ) -> Any:
        """Reply to the conversation that produced the event."""
        if kwargs:
            raise TypeError(f"Unsupported DingTalk send options: {', '.join(kwargs)}")
        if not isinstance(event, MessageEvent):
            raise ValueError("This event has no session webhook or message reply target.")
        if event.self_id != self.self_id:
            raise ValueError("Event belongs to a different bot.")
        if isinstance(message, MessageTemplate):
            message = message.format()
        if not isinstance(message, (str, Message, MessageSegment)):
            raise TypeError("Expected a DingTalk message, segment or string.")
        parts = Message(message)
        if at_sender and event.sender.staff_id:
            parts.append(At(user_id=event.sender.staff_id))
        for segment in parts:
            if isinstance(segment, TemplateCard) or (isinstance(segment, Attachment) and segment.is_outbound):
                if len(parts) != 1:
                    raise ValueError("Send each card or attachment as a separate message.")
                return await send_standalone(self, event, segment)

        if not event.session_webhook:
            raise ValueError("This event has no session webhook for a reply.")
        if event.expires_at and event.expires_at <= time.time() * 1000:
            raise ValueError("The session webhook has expired.")

        return await self.call_api(
            "send",
            webhook=event.session_webhook.get_secret_value(),
            payload=build_reply_payload(parts),
        )


__all__ = ["Bot"]
