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
from .internal.endpoints._base import validate_proactive_target
from .internal.endpoints.auth import fetch_access_token
from .internal.endpoints.media import resolve_max_bytes
from .internal.reply import build_reply_payload, send_outbound_media, send_template_card
from .media import DEFAULT_CHUNK_SIZE, MediaType, read_upload_file
from .message import (
    ActionCard,
    At,
    Attachment,
    File,
    Image,
    Message,
    MessageSegment,
    TemplateCard,
    resolve_file_metadata,
)

if TYPE_CHECKING:
    from .adapter import Adapter

_TOKEN_SAFETY_MARGIN = 60.0


def _extract_download_code(target: str | Attachment, *, max_bytes: int = 0) -> str:
    if isinstance(target, Attachment):
        if max_bytes > 0 and target.size and target.size > max_bytes:
            raise ValueError(f"DingTalk file size ({target.size} bytes) exceeds max_bytes ({max_bytes}).")
        code = target.download_code
    else:
        code = target
    if not code:
        raise ValueError("Attachment has no download_code.")
    return code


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
        self,
        group_id: str,
        msg_key: str,
        msg_param: dict[str, Any] | str,
        *,
        cool_app_code: str | None = None,
    ) -> dict[str, Any]:
        """Send a message to a group."""
        return await self.call_api(
            "send_message",
            group_id=group_id,
            msg_key=msg_key,
            msg_param=msg_param,
            cool_app_code=cool_app_code,
        )

    async def send_private_message(
        self,
        user_ids: Sequence[str],
        msg_key: str,
        msg_param: dict[str, Any] | str,
    ) -> dict[str, Any]:
        """Send a private message to 1–20 staff IDs."""
        return await self.call_api(
            "send_message",
            user_ids=user_ids,
            msg_key=msg_key,
            msg_param=msg_param,
        )

    async def _send_proactive_message(
        self,
        msg_key: str,
        msg_param: dict[str, Any],
        *,
        group_id: str | None,
        user_ids: Sequence[str] | None,
    ) -> dict[str, Any]:
        return await self.call_api(
            "send_message", group_id=group_id, user_ids=user_ids, msg_key=msg_key, msg_param=msg_param
        )

    async def send_link(
        self,
        *,
        text: str,
        title: str,
        message_url: str,
        pic_url: str | None = None,
        group_id: str | None = None,
        user_ids: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        """Send a link."""
        param: dict[str, Any] = {
            "text": text,
            "title": title,
            "messageUrl": message_url,
        }
        if pic_url is not None:
            param["picUrl"] = pic_url
        return await self._send_proactive_message("sampleLink", param, group_id=group_id, user_ids=user_ids)

    async def send_action_card(
        self,
        *,
        title: str,
        text: str,
        single_title: str | None = None,
        single_url: str | None = None,
        buttons: Sequence[tuple[str, str]] | None = None,
        group_id: str | None = None,
        user_ids: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        """Send an action card with a single link or independent buttons."""
        card = ActionCard(title, text, single_title=single_title, single_url=single_url, buttons=buttons)
        return await self._send_proactive_message(
            "sampleActionCard2" if buttons else "sampleActionCard",
            card.to_payload(),
            group_id=group_id,
            user_ids=user_ids,
        )

    async def send_audio(
        self,
        source: bytes | Path | str,
        *,
        duration: int,
        group_id: str | None = None,
        user_ids: Sequence[str] | None = None,
        filename: str | None = None,
    ) -> dict[str, Any]:
        """Send an audio clip."""
        validate_proactive_target(group_id, user_ids)
        media_id = await self._resolve_media_id(source, filename or "audio.mp3", "voice")
        return await self._send_proactive_message(
            "sampleAudio",
            {"mediaId": media_id, "duration": str(duration)},
            group_id=group_id,
            user_ids=user_ids,
        )

    async def send_video(
        self,
        source: bytes | Path | str,
        *,
        duration: int,
        cover: bytes | Path | str | None = None,
        video_type: str = "mp4",
        group_id: str | None = None,
        user_ids: Sequence[str] | None = None,
        filename: str | None = None,
    ) -> dict[str, Any]:
        """Send a video with an optional cover."""
        validate_proactive_target(group_id, user_ids)
        video_media_id = await self._resolve_media_id(source, filename or f"video.{video_type}", "video")
        param: dict[str, Any] = {
            "videoMediaId": video_media_id,
            "videoType": video_type,
            "duration": str(duration),
        }
        if cover is not None:
            param["picMediaId"] = await self._resolve_media_id(cover, "cover.png", "image")
        return await self._send_proactive_message("sampleVideo", param, group_id=group_id, user_ids=user_ids)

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

    # --------------------------------------------------------------------- DING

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

    async def query_group_robots(self, open_conversation_id: str) -> dict[str, Any]:
        """List robot instances in a group."""
        return await self.call_api("query_group_robots", open_conversation_id=open_conversation_id)

    async def set_robot_plugins(self, plugin_info_list: Sequence[dict[str, Any]]) -> dict[str, Any]:
        """Set robot shortcuts."""
        return await self.call_api("set_plugins", plugin_info_list=list(plugin_info_list))

    async def query_robot_plugins(self) -> dict[str, Any]:
        """List robot shortcuts."""
        return await self.call_api("query_plugins")

    async def clear_robot_plugins(self) -> dict[str, Any]:
        """Clear robot shortcuts."""
        return await self.call_api("clear_plugins")

    async def create_template_card(
        self,
        card_template_id: str,
        out_track_id: str,
        open_space_id: str,
        *,
        card_data: dict[str, Any] | None = None,
        private_data: dict[str, Any] | None = None,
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
        out_update_id: str | None = None,
        user_private_data: dict[str, Any] | None = None,
        card_update_options: dict[str, Any] | None = None,
        user_id_type: Literal[1, 2] | None = None,
    ) -> dict[str, Any]:
        """Update a template card instance."""
        return await self.call_api(
            "update_template_card",
            out_track_id=out_track_id,
            card_data=card_data,
            out_update_id=out_update_id,
            user_private_data=user_private_data,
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

    async def _resolve_media_id(self, source: bytes | Path | str, filename: str, media_type: MediaType) -> str:
        """Return an existing reference or upload the media first."""
        if isinstance(source, str):
            return source
        return await self.upload_media(source, filename, media_type=media_type)

    async def send_file(
        self,
        source: bytes | Path | str,
        *,
        group_id: str | None = None,
        user_ids: Sequence[str] | None = None,
        filename: str | None = None,
        file_type: str | None = None,
    ) -> dict[str, Any]:
        """Send a file from bytes, a path or a media ID."""
        validate_proactive_target(group_id, user_ids)
        resolved_name, resolved_type = resolve_file_metadata(source, filename, file_type)
        media_id = await self._resolve_media_id(source, resolved_name, "file")
        return await self._send_proactive_message(
            "sampleFile",
            {
                "mediaId": media_id,
                "fileName": resolved_name,
                "fileType": resolved_type,
            },
            group_id=group_id,
            user_ids=user_ids,
        )

    async def send_image(
        self,
        source: bytes | Path | str,
        *,
        group_id: str | None = None,
        user_ids: Sequence[str] | None = None,
        filename: str | None = None,
    ) -> dict[str, Any]:
        """Send an image from bytes, a path, a URL or a media ID."""
        validate_proactive_target(group_id, user_ids)
        if isinstance(source, Path):
            resolved_name = filename or source.name
        else:
            resolved_name = filename or "image.png"
        photo_url = await self._resolve_media_id(source, resolved_name, "image")
        return await self._send_proactive_message(
            "sampleImageMsg",
            {"photoURL": photo_url},
            group_id=group_id,
            user_ids=user_ids,
        )

    async def get_file_download_url(self, target: str | Attachment) -> str:
        """Exchange an attachment or download code for a temporary URL."""
        return await self.call_api("get_file_download_url", download_code=_extract_download_code(target))

    async def download_file(
        self,
        target: str | Attachment,
        *,
        max_bytes: int | None = None,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
    ) -> bytes:
        """Download an attachment into memory with a size limit."""
        max_download_bytes = resolve_max_bytes(max_bytes, self.adapter.dingtalk_config.dingtalk_max_download_bytes)
        return await self.call_api(
            "download_file",
            download_code=_extract_download_code(target, max_bytes=max_download_bytes),
            max_bytes=max_download_bytes,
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
        max_bytes = resolve_max_bytes(max_bytes, 0)
        return await self.call_api(
            "download_file_to_path",
            download_code=_extract_download_code(target, max_bytes=max_bytes),
            dest=Path(dest),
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
            if isinstance(segment, TemplateCard):
                if len(parts) != 1:
                    raise ValueError("Send each card as a separate message.")
                return await send_template_card(self, event, segment)
            if isinstance(segment, (File, Image)) and segment.is_outbound:
                if len(parts) != 1:
                    raise ValueError("Send each file or image as a separate message.")
                return await send_outbound_media(self, event, segment)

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
