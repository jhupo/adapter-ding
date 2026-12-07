"""NoneBot representation of a single DingTalk Stream robot."""

from pathlib import Path
import time
from typing import TYPE_CHECKING, Any, Literal
from typing_extensions import override

import anyio

from nonebot.adapters import Bot as BaseBot
from nonebot.adapters import Event, Message, MessageSegment, MessageTemplate

from .config import BotInfo
from .event import MessageEvent
from .exception import StreamProtocolError
from .media import DEFAULT_CHUNK_SIZE, MediaType
from .message import At, Attachment, Card, File, Image, Markdown, Text

if TYPE_CHECKING:
    from .adapter import Adapter


async def _resolve_file_payload(
    source: bytes | Path | str,
) -> tuple[bytes | None, str | None]:
    if isinstance(source, Path):
        return await anyio.Path(source).read_bytes(), source.name
    if isinstance(source, bytes):
        return source, None
    return None, None


def _validate_proactive_target(
    group_id: str | None, user_ids: list[str] | tuple[str, ...] | None
) -> None:
    if (group_id is None) == (user_ids is None):
        raise ValueError("Specify exactly one of group_id or user_ids.")


def _extract_download_code(target: str | Attachment, *, max_bytes: int = 0) -> str:
    if isinstance(target, Attachment):
        if max_bytes > 0 and target.size and target.size > max_bytes:
            raise ValueError(
                f"DingTalk file size ({target.size} bytes) exceeds "
                f"max_bytes ({max_bytes})."
            )
        code = target.download_code
    else:
        code = target
    if not code:
        raise ValueError("Attachment has no download_code.")
    return code


class Bot(BaseBot):
    adapter: "Adapter"

    def __init__(self, adapter: "Adapter", config: BotInfo) -> None:
        super().__init__(adapter, config.client_id)
        self.info = config
        self._token: str | None = None
        self._token_expires = 0.0
        self._token_lock = anyio.Lock()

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

    async def send_group_message(
        self,
        group_id: str,
        msg_key: str,
        msg_param: dict[str, Any],
    ) -> dict[str, Any]:
        """Proactively send a robot message to a group conversation."""
        return await self.call_api(
            "send_message",
            group_id=group_id,
            msg_key=msg_key,
            msg_param=msg_param,
        )

    async def send_private_message(
        self,
        user_ids: list[str] | tuple[str, ...],
        msg_key: str,
        msg_param: dict[str, Any],
    ) -> dict[str, Any]:
        """Proactively send a robot message to 1..20 staff IDs."""
        return await self.call_api(
            "send_message",
            user_ids=list(user_ids),
            msg_key=msg_key,
            msg_param=msg_param,
        )

    async def send_card(
        self,
        target: str,
        messages: list[dict[str, Any]],
        summary: str,
        *,
        annotations: list[dict[str, str]] | None = None,
        flow_status: Literal["PROCESSING", "FINISH", "CONFIRMING"] = "FINISH",
    ) -> dict[str, Any]:
        """Create and deliver an A2UI v1.0 interactive card."""
        return await self.call_api(
            "send_card",
            target=target,
            messages=messages,
            summary=summary,
            annotations=annotations or [],
            flow_status=flow_status,
        )

    async def update_card(
        self,
        out_track_id: str,
        out_update_id: str,
        messages: list[dict[str, Any]],
        *,
        flow_status: str = "FINISH",
    ) -> dict[str, Any]:
        """Update an existing A2UI card instance."""
        return await self.call_api(
            "update_card",
            out_track_id=out_track_id,
            out_update_id=out_update_id,
            messages=messages,
            flow_status=flow_status,
        )

    async def upload_media(
        self,
        data: bytes | Path,
        filename: str | None = None,
        *,
        media_type: MediaType = "file",
        content_type: str | None = None,
    ) -> str:
        """Upload a file/image/voice/video payload and return its DingTalk media_id."""
        raw, path_name = await _resolve_file_payload(data)
        if raw is None:
            raise TypeError("data must be bytes or Path.")
        resolved_name = filename or path_name or f"upload.{media_type}"
        return await self.call_api(
            "upload_media",
            data=raw,
            filename=resolved_name,
            media_type=media_type,
            content_type=content_type,
        )

    async def send_file(
        self,
        source: bytes | Path | str,
        *,
        group_id: str | None = None,
        user_ids: list[str] | tuple[str, ...] | None = None,
        filename: str | None = None,
        file_type: str | None = None,
    ) -> dict[str, Any]:
        """Send a file (bytes, Path, or existing media_id) to a group or users."""
        _validate_proactive_target(group_id, user_ids)
        raw, path_name = await _resolve_file_payload(source)
        resolved_name = filename or path_name or "file.bin"
        resolved_type = (
            file_type or Path(resolved_name).suffix.lstrip(".") or "bin"
        )
        if raw is not None:
            media_id = await self.upload_media(
                raw, resolved_name, media_type="file"
            )
        else:
            media_id = str(source)
        param = {
            "mediaId": media_id,
            "fileName": resolved_name,
            "fileType": resolved_type,
        }
        if group_id is not None:
            return await self.send_group_message(group_id, "sampleFile", param)
        if user_ids is not None:
            return await self.send_private_message(user_ids, "sampleFile", param)
        raise ValueError("Specify exactly one of group_id or user_ids.")

    async def send_image(
        self,
        source: bytes | Path | str,
        *,
        group_id: str | None = None,
        user_ids: list[str] | tuple[str, ...] | None = None,
        filename: str | None = None,
    ) -> dict[str, Any]:
        """Send an image (bytes, Path, URL, or media_id) to a group or users."""
        _validate_proactive_target(group_id, user_ids)
        raw, path_name = await _resolve_file_payload(source)
        if raw is not None:
            photo_url = await self.upload_media(
                raw, filename or path_name or "image.png", media_type="image"
            )
        else:
            photo_url = str(source)
        param = {"photoURL": photo_url}
        if group_id is not None:
            return await self.send_group_message(group_id, "sampleImageMsg", param)
        if user_ids is not None:
            return await self.send_private_message(user_ids, "sampleImageMsg", param)
        raise ValueError("Specify exactly one of group_id or user_ids.")

    async def get_file_url(self, target: str | Attachment) -> str:
        """Exchange a downloadCode (or Attachment segment) for a temporary URL."""
        code = _extract_download_code(target)
        return await self.call_api("get_file_url", download_code=code)

    async def download_file(
        self,
        target: str | Attachment,
        *,
        max_bytes: int | None = None,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
    ) -> bytes:
        """Stream-download a message attachment into bytes with max_bytes protection."""
        effective_max = (
            self.adapter.dingtalk_config.dingtalk_max_download_bytes
            if max_bytes is None
            else max_bytes
        )
        code = _extract_download_code(target, max_bytes=effective_max)
        return await self.call_api(
            "download_file",
            download_code=code,
            max_bytes=effective_max,
            chunk_size=chunk_size,
        )

    async def download_file_to(
        self,
        target: str | Attachment,
        dest: Path | str,
        *,
        max_bytes: int = 0,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
    ) -> int:
        """Stream-download a message attachment directly to disk (O(1) memory)."""
        code = _extract_download_code(target, max_bytes=max_bytes)
        return await self.call_api(
            "download_file_to",
            download_code=code,
            dest=Path(dest),
            max_bytes=max_bytes,
            chunk_size=chunk_size,
        )

    async def _send_outbound_media(self, event: MessageEvent, seg: File | Image) -> Any:
        if event.conversation.kind == "group" and event.conversation.id:
            target_kwargs: dict[str, Any] = {"group_id": event.conversation.id}
        elif event.conversation.kind == "private" and event.sender.staff_id:
            target_kwargs = {"user_ids": [event.sender.staff_id]}
        else:
            raise ValueError("Media delivery requires a group ID or private staff ID.")

        if isinstance(seg, File):
            source: bytes | Path | str
            if seg.data.get("content") is not None:
                source = seg.data["content"]
            elif seg.data.get("path") is not None:
                source = Path(seg.data["path"])
            else:
                source = str(seg.data["media_id"])
            return await self.send_file(
                source,
                filename=seg.data.get("name"),
                file_type=seg.data.get("file_type"),
                **target_kwargs,
            )

        if seg.data.get("content") is not None:
            img_src: bytes | Path | str = seg.data["content"]
        elif seg.data.get("path") is not None:
            img_src = Path(seg.data["path"])
        elif seg.data.get("url") is not None:
            img_src = str(seg.data["url"])
        else:
            img_src = str(seg.data["media_id"])
        return await self.send_image(
            img_src,
            filename=seg.data.get("name"),
            **target_kwargs,
        )

    @override
    async def send(
        self,
        event: Event,
        message: str | Message | MessageSegment | MessageTemplate,
        *,
        at_sender: bool = False,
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

        if isinstance(message, Message):
            if any(isinstance(s, Card) for s in message):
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
                return await self.call_api(
                    "send_card", target=target, **message[0].data
                )

            outbound_media = [
                s
                for s in message
                if isinstance(s, (File, Image)) and s.is_outbound
            ]
            if outbound_media:
                if len(message) != 1:
                    raise ValueError("Send each file or image as a separate message.")
                return await self._send_outbound_media(event, outbound_media[0])

        if not event.session_webhook:
            raise ValueError("This event has no session webhook for a reply.")
        if event.expires_at and event.expires_at <= time.time() * 1000:
            raise ValueError("The session webhook has expired.")

        at_user_ids: list[str] = []
        is_at_all = False
        markdown_seg: Markdown | None = None
        text_parts: list[str] = []

        if isinstance(message, Message):
            for seg in message:
                if isinstance(seg, Text):
                    text_parts.append(seg.data["text"])
                elif isinstance(seg, Markdown):
                    if markdown_seg is not None:
                        raise ValueError("Send each markdown block separately.")
                    markdown_seg = seg
                elif isinstance(seg, At):
                    if seg.data.get("is_all"):
                        is_at_all = True
                    elif uid := seg.data.get("user_id"):
                        if uid not in at_user_ids:
                            at_user_ids.append(uid)
                else:
                    raise ValueError(
                        "Session replies support text, markdown, "
                        "and @mention segments only."
                    )
        else:
            text_parts.append(str(message))

        if (
            at_sender
            and event.sender.staff_id
            and event.sender.staff_id not in at_user_ids
        ):
            at_user_ids.append(event.sender.staff_id)

        at_block: dict[str, Any] = {}
        if at_user_ids:
            at_block["atUserIds"] = at_user_ids
        if is_at_all:
            at_block["isAtAll"] = True

        if markdown_seg is not None:
            md_text = markdown_seg.data["text"]
            if text_parts:
                md_text = "".join(text_parts) + "\n" + md_text
            payload: dict[str, Any] = {
                "msgtype": "markdown",
                "markdown": {"title": markdown_seg.data["title"], "text": md_text},
            }
            if at_block:
                payload["at"] = at_block
            return await self.call_api(
                "send",
                webhook=event.session_webhook.get_secret_value(),
                payload=payload,
            )

        content = "".join(text_parts)
        if not content:
            raise ValueError("Cannot send an empty text reply.")
        payload = {"msgtype": "text", "text": {"content": content}}
        if at_block:
            payload["at"] = at_block
        return await self.call_api(
            "send",
            webhook=event.session_webhook.get_secret_value(),
            payload=payload,
        )
