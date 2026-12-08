"""会话回复的内部实现：消息段拼装、出站媒体与模板卡片的投递。"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from nonebot.adapters import MessageSegment
from nonebot.adapters.dingtalk.message import (
    ActionCard,
    At,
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
    from nonebot.adapters.dingtalk.bot import Bot
    from nonebot.adapters.dingtalk.event import MessageEvent

_GROUP_CARD_SPACE = "dtv1.card//IM_GROUP.{}"
_ROBOT_CARD_SPACE = "dtv1.card//IM_ROBOT.{}"


def reply_payload(parts: Sequence[MessageSegment]) -> dict[str, Any]:
    """把回复消息段拼成 sessionWebhook 接受的消息体。"""
    texts = [seg for seg in parts if isinstance(seg, Text)]
    markdowns = [seg for seg in parts if isinstance(seg, Markdown)]
    ats = [seg for seg in parts if isinstance(seg, At)]
    others = [seg for seg in parts if not isinstance(seg, (Text, Markdown, At))]

    if len(others) > 1:
        raise ValueError("DingTalk replies accept at most one non-text segment.")
    if markdowns and texts and others:
        raise ValueError(
            "Markdown replies cannot be combined with other message types."
        )

    at_block: dict[str, Any] = {}
    at_user_ids = list(
        dict.fromkeys(seg.data["user_id"] for seg in ats if seg.data.get("user_id"))
    )
    if at_user_ids:
        at_block["atUserIds"] = at_user_ids
    if any(seg.data.get("is_all") for seg in ats):
        at_block["isAtAll"] = True

    if markdowns:
        if len(markdowns) > 1:
            raise ValueError("Send each markdown block separately.")
        payload: dict[str, Any] = {
            "msgtype": "markdown",
            "markdown": {
                "title": markdowns[0].data["title"],
                "text": "\n\n".join(
                    [*[seg.data["text"] for seg in texts], markdowns[0].data["text"]]
                ),
            },
        }
        if at_block:
            payload["at"] = at_block
        return payload

    if others:
        return _other_payload(others[0])

    content = "".join(seg.data["text"] for seg in texts)
    if not content:
        raise ValueError("Cannot send an empty text reply.")
    payload = {"msgtype": "text", "text": {"content": content}}
    if at_block:
        payload["at"] = at_block
    return payload


def _other_payload(seg: MessageSegment) -> dict[str, Any]:
    if isinstance(seg, Link):
        link: dict[str, Any] = {
            "text": seg.data["text"],
            "title": seg.data["title"],
            "messageUrl": seg.data["message_url"],
        }
        if seg.data.get("pic_url"):
            link["picUrl"] = seg.data["pic_url"]
        return {"msgtype": "link", "link": link}

    if isinstance(seg, ActionCard):
        action_card: dict[str, Any] = {
            "title": seg.data["title"],
            "text": seg.data["text"],
        }
        if seg.data.get("buttons"):
            action_card["btnOrientation"] = seg.data["btn_orientation"]
            action_card["btns"] = seg.data["buttons"]
        else:
            action_card["singleTitle"] = seg.data["single_title"]
            action_card["singleURL"] = seg.data["single_url"]
        return {"msgtype": "actionCard", "actionCard": action_card}

    if isinstance(seg, FeedCard):
        return {"msgtype": "feedCard", "feedCard": {"links": seg.data["links"]}}

    if isinstance(seg, Empty):
        return {"msgtype": "empty"}

    raise ValueError(
        "Session replies support text, markdown, @mention, link, "
        "actionCard, feedCard and empty segments only."
    )


def _delivery_target(event: MessageEvent) -> tuple[str, str]:
    """返回投递目标：("group", openConversationId) 或 ("private", staffId)。"""
    if event.conversation.kind == "group" and event.conversation.id:
        return "group", event.conversation.id
    if event.conversation.kind == "private" and event.sender.staff_id:
        return "private", event.sender.staff_id
    raise ValueError("Delivery requires a group ID or private staff ID.")


def _media_source(seg: File | Image) -> bytes | Path | str:
    # File 段没有 url，只有 Image 段会走到 url 分支。
    data = seg.data
    if data.get("content") is not None:
        return data["content"]
    if data.get("path") is not None:
        return Path(data["path"])
    if data.get("url") is not None:
        return str(data["url"])
    return str(data["media_id"])


async def send_outbound_media(bot: Bot, event: MessageEvent, seg: File | Image) -> Any:
    """回复里带出站媒体段时，先上传再主动发送。"""
    kind, target = _delivery_target(event)
    target_kwargs: dict[str, Any] = (
        {"group_id": target} if kind == "group" else {"user_ids": [target]}
    )
    source = _media_source(seg)
    if isinstance(seg, File):
        return await bot.send_file(
            source,
            filename=seg.data.get("name"),
            file_type=seg.data.get("file_type"),
            **target_kwargs,
        )
    return await bot.send_image(source, filename=seg.data.get("name"), **target_kwargs)


async def send_template_card(bot: Bot, event: MessageEvent, seg: Card) -> Any:
    """按事件会话选择投放场域并创建模板卡片。"""
    kind, target = _delivery_target(event)
    if kind == "group":
        open_space_id = _GROUP_CARD_SPACE.format(target)
        deliver: dict[str, Any] = {
            "im_group_open_deliver_model": {"robotCode": bot.self_id}
        }
    else:
        open_space_id = _ROBOT_CARD_SPACE.format(target)
        deliver = {"im_robot_open_deliver_model": {"robotCode": bot.self_id}}
    return await bot.create_template_card(
        seg.data["card_template_id"],
        seg.data["out_track_id"],
        open_space_id,
        card_data=seg.data["card_data"],
        private_data=seg.data["private_data"],
        **deliver,
    )
