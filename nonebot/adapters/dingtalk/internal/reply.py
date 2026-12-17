"""Compose session replies and deliver outbound media and template cards."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from nonebot.adapters import MessageSegment
from nonebot.adapters.dingtalk.message import (
    ActionCard,
    At,
    Empty,
    FeedCard,
    File,
    Image,
    Link,
    Markdown,
    TemplateCard,
    Text,
)

if TYPE_CHECKING:
    from nonebot.adapters.dingtalk.bot import Bot
    from nonebot.adapters.dingtalk.event import MessageEvent

_GROUP_CARD_SPACE = "dtv1.card//IM_GROUP.{}"
_ROBOT_CARD_SPACE = "dtv1.card//IM_ROBOT.{}"


def build_reply_payload(parts: Sequence[MessageSegment]) -> dict[str, Any]:
    """Build the session webhook payload."""
    texts = [segment for segment in parts if isinstance(segment, Text)]
    markdowns = [segment for segment in parts if isinstance(segment, Markdown)]
    mentions = [segment for segment in parts if isinstance(segment, At)]
    standalone_segments = [segment for segment in parts if not isinstance(segment, (Text, Markdown, At))]

    if len(standalone_segments) > 1:
        raise ValueError("DingTalk replies accept at most one non-text segment.")
    if markdowns and standalone_segments:
        raise ValueError("Markdown replies cannot be combined with other message types.")

    if standalone_segments:
        if len(parts) != 1:
            raise ValueError("Standalone replies cannot be combined with text or mentions.")
        return _build_standalone_payload(standalone_segments[0])

    at_block: dict[str, Any] = {}
    at_user_ids = list(dict.fromkeys(segment.data["user_id"] for segment in mentions if segment.data.get("user_id")))
    if at_user_ids:
        at_block["atUserIds"] = at_user_ids
    if any(segment.data.get("is_all") for segment in mentions):
        at_block["isAtAll"] = True

    if markdowns:
        if len(markdowns) > 1:
            raise ValueError("Send each markdown block separately.")
        payload: dict[str, Any] = {
            "msgtype": "markdown",
            "markdown": {
                "title": markdowns[0].data["title"],
                "text": "\n\n".join([*[segment.data["text"] for segment in texts], markdowns[0].data["text"]]),
            },
        }
        if at_block:
            payload["at"] = at_block
        return payload

    content = "".join(segment.data["text"] for segment in texts)
    if not content:
        raise ValueError("Cannot send an empty text reply.")
    payload = {"msgtype": "text", "text": {"content": content}}
    if at_block:
        payload["at"] = at_block
    return payload


def _build_standalone_payload(segment: MessageSegment) -> dict[str, Any]:
    if isinstance(segment, Link):
        link: dict[str, Any] = {
            "text": segment.data["text"],
            "title": segment.data["title"],
            "messageUrl": segment.data["message_url"],
        }
        if segment.data.get("pic_url"):
            link["picUrl"] = segment.data["pic_url"]
        return {"msgtype": "link", "link": link}

    if isinstance(segment, ActionCard):
        return {"msgtype": "actionCard", "actionCard": segment.to_payload()}

    if isinstance(segment, FeedCard):
        return {"msgtype": "feedCard", "feedCard": {"links": segment.data["links"]}}

    if isinstance(segment, Empty):
        return {"msgtype": "empty"}

    raise ValueError(
        "Session replies support text, markdown, @mention, link, actionCard, feedCard and empty segments only."
    )


def _resolve_delivery_target(event: MessageEvent) -> tuple[str, str]:
    """Resolve a group conversation ID or a private staff ID."""
    if event.conversation.kind == "group" and event.conversation.id:
        return "group", event.conversation.id
    if event.conversation.kind == "private" and event.sender.staff_id:
        return "private", event.sender.staff_id
    raise ValueError("Delivery requires a group ID or private staff ID.")


def _resolve_media_source(segment: File | Image) -> bytes | Path | str:

    data = segment.data
    if data.get("content") is not None:
        return data["content"]
    if data.get("path") is not None:
        return Path(data["path"])
    if data.get("url") is not None:
        return str(data["url"])
    return str(data["media_id"])


async def send_outbound_media(bot: Bot, event: MessageEvent, segment: File | Image) -> Any:
    """Deliver an outbound media segment to the originating conversation."""
    kind, target = _resolve_delivery_target(event)
    target_kwargs: dict[str, Any] = {"group_id": target} if kind == "group" else {"user_ids": [target]}
    source = _resolve_media_source(segment)
    if isinstance(segment, File):
        return await bot.send_file(
            source,
            filename=segment.data.get("name"),
            file_type=segment.data.get("file_type"),
            **target_kwargs,
        )
    return await bot.send_image(source, filename=segment.data.get("name"), **target_kwargs)


async def send_template_card(bot: Bot, event: MessageEvent, segment: TemplateCard) -> Any:
    """Create and deliver a template card in the originating conversation."""
    kind, target = _resolve_delivery_target(event)
    if kind == "group":
        open_space_id = _GROUP_CARD_SPACE.format(target)
        delivery_options: dict[str, Any] = {"im_group_open_deliver_model": {"robotCode": bot.self_id}}
    else:
        open_space_id = _ROBOT_CARD_SPACE.format(target)
        delivery_options = {"im_robot_open_deliver_model": {"robotCode": bot.self_id}}
    return await bot.create_template_card(
        segment.data["card_template_id"],
        segment.data["out_track_id"],
        open_space_id,
        card_data=segment.data["card_data"],
        private_data=segment.data["private_data"],
        **delivery_options,
    )
