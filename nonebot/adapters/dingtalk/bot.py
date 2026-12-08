"""单个钉钉机器人的 NoneBot 侧门面。"""

from collections.abc import Sequence
from pathlib import Path
import time
from typing import TYPE_CHECKING, Any, Literal
from typing_extensions import override

import anyio

from nonebot.adapters import Bot as BaseBot
from nonebot.adapters import Event, Message, MessageSegment, MessageTemplate

from .config import BotInfo
from .event import MessageEvent
from .internal.endpoints.auth import fetch_access_token
from .media import DEFAULT_CHUNK_SIZE, MediaType
from .message import (
    ActionCard,
    At,
    Attachment,
    Card,
    Empty,
    FeedCard,
    File,
    Image,
    Link,
    Markdown,
    Text,
)

if TYPE_CHECKING:
    from .adapter import Adapter

_TOKEN_SAFETY_MARGIN = 60.0


def _validate_proactive_target(
    group_id: str | None, user_ids: Sequence[str] | None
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
                token, expire_in = await fetch_access_token(
                    self.adapter,
                    self.self_id,
                    self.info.client_secret.get_secret_value(),
                )
                self._token = token
                self._token_expires = time.monotonic() + max(
                    0, expire_in - _TOKEN_SAFETY_MARGIN
                )
            return self._token

    # ------------------------------------------------------------------ 主动发送

    async def send_group_message(
        self,
        group_id: str,
        msg_key: str,
        msg_param: dict[str, Any] | str,
        *,
        cool_app_code: str | None = None,
    ) -> dict[str, Any]:
        """向群会话主动发送机器人消息。"""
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
        """向 1..20 个 staffId 主动发送单聊消息。"""
        return await self.call_api(
            "send_message",
            user_ids=list(user_ids),
            msg_key=msg_key,
            msg_param=msg_param,
        )

    async def _send_template(
        self,
        msg_key: str,
        msg_param: dict[str, Any],
        *,
        group_id: str | None,
        user_ids: Sequence[str] | None,
    ) -> dict[str, Any]:
        _validate_proactive_target(group_id, user_ids)
        if group_id is not None:
            return await self.send_group_message(group_id, msg_key, msg_param)
        if user_ids is None:
            raise ValueError("Specify exactly one of group_id or user_ids.")
        return await self.send_private_message(user_ids, msg_key, msg_param)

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
        """主动发送链接消息。"""
        param: dict[str, Any] = {
            "text": text,
            "title": title,
            "messageUrl": message_url,
        }
        if pic_url is not None:
            param["picUrl"] = pic_url
        return await self._send_template(
            "sampleLink", param, group_id=group_id, user_ids=user_ids
        )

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
        """主动发送整体跳转或独立跳转的 actionCard 消息。"""
        if (single_title is None) == (buttons is None):
            raise ValueError(
                "Specify exactly one of single_title/single_url or buttons."
            )
        if buttons is not None:
            msg_key = "sampleActionCard2"
            param: dict[str, Any] = {
                "title": title,
                "text": text,
                "btnOrientation": "0",
                "btns": [
                    {"title": button_title, "actionURL": action_url}
                    for button_title, action_url in buttons
                ],
            }
        else:
            if not single_url:
                raise ValueError("single_title requires single_url.")
            msg_key = "sampleActionCard"
            param = {
                "title": title,
                "text": text,
                "singleTitle": single_title,
                "singleURL": single_url,
            }
        return await self._send_template(
            msg_key, param, group_id=group_id, user_ids=user_ids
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
        """主动发送语音消息。"""
        media_id = await self._media_id(source, filename or "audio.mp3", "voice")
        return await self._send_template(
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
        """主动发送视频消息。"""
        video_media_id = await self._media_id(
            source, filename or f"video.{video_type}", "video"
        )
        param: dict[str, Any] = {
            "videoMediaId": video_media_id,
            "videoType": video_type,
            "duration": str(duration),
        }
        if cover is not None:
            param["picMediaId"] = await self._media_id(cover, "cover.png", "image")
        return await self._send_template(
            "sampleVideo", param, group_id=group_id, user_ids=user_ids
        )

    # ------------------------------------------------------------ 查询与撤回

    async def query_group_message_read(
        self,
        open_conversation_id: str,
        process_query_key: str,
        *,
        max_results: int = 100,
        next_token: str | None = None,
    ) -> dict[str, Any]:
        """查询群聊消息的已读状态。"""
        return await self.call_api(
            "query_group_read",
            open_conversation_id=open_conversation_id,
            process_query_key=process_query_key,
            max_results=max_results,
            next_token=next_token,
        )

    async def query_private_message_read(
        self, process_query_key: str
    ) -> dict[str, Any]:
        """查询单聊消息的已读状态（24 小时内有效）。"""
        return await self.call_api(
            "query_private_read", process_query_key=process_query_key
        )

    async def recall_group_messages(
        self, open_conversation_id: str, process_query_keys: Sequence[str]
    ) -> dict[str, Any]:
        """撤回群聊消息（单次最多 20 条）。"""
        return await self.call_api(
            "recall_group_messages",
            open_conversation_id=open_conversation_id,
            process_query_keys=list(process_query_keys),
        )

    async def recall_private_messages(
        self, process_query_keys: Sequence[str]
    ) -> dict[str, Any]:
        """撤回单聊消息（单次最多 20 条，24 小时内有效）。"""
        return await self.call_api(
            "recall_private_messages",
            process_query_keys=list(process_query_keys),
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
        """发送 DING（应用内最多 200 人，短信/电话最多 20 人）。"""
        return await self.call_api(
            "send_ding",
            content=content,
            receiver_user_ids=list(receiver_user_ids),
            remind_type=remind_type,
            call_voice=call_voice,
        )

    async def recall_ding(self, open_ding_id: str) -> dict[str, Any]:
        """撤回 DING（须使用发送时的同一 robotCode）。"""
        return await self.call_api("recall_ding", open_ding_id=open_ding_id)

    # --------------------------------------------------------------- 机器人管理

    async def query_group_robots(self, open_conversation_id: str) -> dict[str, Any]:
        """查询群内的机器人实例列表。"""
        return await self.call_api(
            "query_group_robots", open_conversation_id=open_conversation_id
        )

    async def set_robot_plugins(
        self, plugin_info_list: Sequence[dict[str, Any]]
    ) -> dict[str, Any]:
        """设置机器人快捷入口。"""
        return await self.call_api(
            "set_plugins", plugin_info_list=list(plugin_info_list)
        )

    async def query_robot_plugins(self) -> dict[str, Any]:
        """查询机器人快捷入口。"""
        return await self.call_api("query_plugins")

    async def clear_robot_plugins(self) -> dict[str, Any]:
        """清空机器人快捷入口。"""
        return await self.call_api("clear_plugins")

    # --------------------------------------------------------------- 模板卡片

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
        """创建并投放新版卡片平台的模板卡片实例（回调固定走 Stream）。"""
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
        """更新模板卡片实例。"""
        return await self.call_api(
            "update_template_card",
            out_track_id=out_track_id,
            card_data=card_data,
            out_update_id=out_update_id,
            user_private_data=user_private_data,
            card_update_options=card_update_options,
            user_id_type=user_id_type,
        )

    # ------------------------------------------------------------------- 媒体

    async def upload_media(
        self,
        data: bytes | Path,
        filename: str | None = None,
        *,
        media_type: MediaType = "file",
        content_type: str | None = None,
    ) -> str:
        """上传文件/图片/语音/视频并返回 media_id。"""
        if isinstance(data, Path):
            raw = await anyio.Path(data).read_bytes()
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

    async def _media_id(
        self, source: bytes | Path | str, filename: str, media_type: MediaType
    ) -> str:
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
        """主动发送文件（bytes、Path 或已有 media_id）。"""
        _validate_proactive_target(group_id, user_ids)
        if isinstance(source, Path):
            resolved_name = filename or source.name
        else:
            resolved_name = filename or "file.bin"
        resolved_type = (
            file_type or Path(resolved_name).suffix.lstrip(".") or "bin"
        )
        media_id = await self._media_id(source, resolved_name, "file")
        return await self._send_template(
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
        """主动发送图片（bytes、Path、URL 或已有 media_id）。"""
        _validate_proactive_target(group_id, user_ids)
        if isinstance(source, Path):
            resolved_name = filename or source.name
        else:
            resolved_name = filename or "image.png"
        photo_url = await self._media_id(source, resolved_name, "image")
        return await self._send_template(
            "sampleImageMsg",
            {"photoURL": photo_url},
            group_id=group_id,
            user_ids=user_ids,
        )

    async def get_file_url(self, target: str | Attachment) -> str:
        """把 downloadCode（或附件段）换成临时 downloadUrl。"""
        return await self.call_api(
            "get_file_url", download_code=_extract_download_code(target)
        )

    async def download_file(
        self,
        target: str | Attachment,
        *,
        max_bytes: int | None = None,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
    ) -> bytes:
        """流式下载消息附件到内存，max_bytes 双重保护。"""
        effective_max = (
            self.adapter.dingtalk_config.dingtalk_max_download_bytes
            if max_bytes is None
            else max_bytes
        )
        return await self.call_api(
            "download_file",
            download_code=_extract_download_code(target, max_bytes=effective_max),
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
        filename: str | None = None,
    ) -> int:
        """流式下载消息附件直接落盘（O(1) 内存）。"""
        return await self.call_api(
            "download_file_to",
            download_code=_extract_download_code(target, max_bytes=max_bytes),
            dest=Path(dest),
            max_bytes=max_bytes,
            chunk_size=chunk_size,
            filename=filename,
        )

    # ------------------------------------------------------------------- 回复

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

        image_source: bytes | Path | str
        if seg.data.get("content") is not None:
            image_source = seg.data["content"]
        elif seg.data.get("path") is not None:
            image_source = Path(seg.data["path"])
        elif seg.data.get("url") is not None:
            image_source = str(seg.data["url"])
        else:
            image_source = str(seg.data["media_id"])
        return await self.send_image(
            image_source, filename=seg.data.get("name"), **target_kwargs
        )

    async def _send_card(self, event: MessageEvent, seg: Card) -> Any:
        if event.conversation.kind == "group" and event.conversation.id:
            open_space_id = f"dtv1.card//IM_GROUP.{event.conversation.id}"
            deliver: dict[str, Any] = {
                "im_group_open_deliver_model": {"robotCode": self.self_id}
            }
        elif event.conversation.kind == "private" and event.sender.staff_id:
            open_space_id = f"dtv1.card//IM_ROBOT.{event.sender.staff_id}"
            deliver = {"im_robot_open_deliver_model": {"robotCode": self.self_id}}
        else:
            raise ValueError(
                "Card delivery requires a group ID or private staff ID."
            )
        return await self.create_template_card(
            seg.data["card_template_id"],
            seg.data["out_track_id"],
            open_space_id,
            card_data=seg.data["card_data"],
            private_data=seg.data["private_data"],
            **deliver,
        )

    @staticmethod
    def _reply_payload(parts: list[Any]) -> dict[str, Any]:
        texts = [seg for seg in parts if isinstance(seg, Text)]
        markdowns = [seg for seg in parts if isinstance(seg, Markdown)]
        ats = [seg for seg in parts if isinstance(seg, At)]
        others = [
            seg for seg in parts if not isinstance(seg, (Text, Markdown, At))
        ]

        if len(others) > 1:
            raise ValueError("DingTalk replies accept at most one non-text segment.")
        if markdowns and texts and others:
            raise ValueError(
                "Markdown replies cannot be combined with other message types."
            )

        at_block: dict[str, Any] = {}
        at_user_ids = list(
            dict.fromkeys(
                seg.data["user_id"] for seg in ats if seg.data.get("user_id")
            )
        )
        if at_user_ids:
            at_block["atUserIds"] = at_user_ids
        if any(seg.data.get("is_all") for seg in ats):
            at_block["isAtAll"] = True

        if markdowns:
            if len(markdowns) > 1:
                raise ValueError("Send each markdown block separately.")
            md_text = "\n\n".join(
                [*[seg.data["text"] for seg in texts], markdowns[0].data["text"]]
            )
            payload: dict[str, Any] = {
                "msgtype": "markdown",
                "markdown": {
                    "title": markdowns[0].data["title"],
                    "text": md_text,
                },
            }
            if at_block:
                payload["at"] = at_block
            return payload

        if others:
            other = others[0]
            if isinstance(other, Link):
                link: dict[str, Any] = {
                    "text": other.data["text"],
                    "title": other.data["title"],
                    "messageUrl": other.data["message_url"],
                }
                if other.data.get("pic_url"):
                    link["picUrl"] = other.data["pic_url"]
                return {"msgtype": "link", "link": link}
            if isinstance(other, ActionCard):
                action_card: dict[str, Any] = {
                    "title": other.data["title"],
                    "text": other.data["text"],
                }
                if other.data.get("buttons"):
                    action_card["btnOrientation"] = other.data["btn_orientation"]
                    action_card["btns"] = other.data["buttons"]
                else:
                    action_card["singleTitle"] = other.data["single_title"]
                    action_card["singleURL"] = other.data["single_url"]
                return {"msgtype": "actionCard", "actionCard": action_card}
            if isinstance(other, FeedCard):
                return {
                    "msgtype": "feedCard",
                    "feedCard": {"links": other.data["links"]},
                }
            if isinstance(other, Empty):
                return {"msgtype": "empty"}
            raise ValueError(
                "Session replies support text, markdown, @mention, link, "
                "actionCard, feedCard and empty segments only."
            )

        content = "".join(seg.data["text"] for seg in texts)
        if not content:
            raise ValueError("Cannot send an empty text reply.")
        payload = {"msgtype": "text", "text": {"content": content}}
        if at_block:
            payload["at"] = at_block
        return payload

    @override
    async def send(
        self,
        event: Event,
        message: str | Message | MessageSegment | MessageTemplate,
        *,
        at_sender: bool = False,
        **kwargs: Any,
    ) -> Any:
        """回复产生该事件的会话。"""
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
            if any(isinstance(seg, Card) for seg in message):
                if len(message) != 1:
                    raise ValueError("Send each card as a separate message.")
                return await self._send_card(event, message[0])

            outbound_media = [
                seg
                for seg in message
                if isinstance(seg, (File, Image)) and seg.is_outbound
            ]
            if outbound_media:
                if len(message) != 1:
                    raise ValueError("Send each file or image as a separate message.")
                return await self._send_outbound_media(event, outbound_media[0])
            parts: list[Any] = list(message)
        else:
            parts = [Text(str(message))]

        if not event.session_webhook:
            raise ValueError("This event has no session webhook for a reply.")
        if event.expires_at and event.expires_at <= time.time() * 1000:
            raise ValueError("The session webhook has expired.")

        if at_sender and event.sender.staff_id:
            parts.append(At(user_id=event.sender.staff_id))

        return await self.call_api(
            "send",
            webhook=event.session_webhook.get_secret_value(),
            payload=self._reply_payload(parts),
        )


__all__ = ["Bot"]
