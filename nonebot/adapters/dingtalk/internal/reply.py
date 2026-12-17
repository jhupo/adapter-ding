"""Compose session replies and deliver outbound media and template cards."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from nonebot.adapters import MessageSegment
from nonebot.adapters.dingtalk.message import (
    ActionCard,
    At,
    Attachment,
    Empty,
    FeedCard,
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
    else:
        content = "".join(segment.data["text"] for segment in texts)
        if not content:
            raise ValueError("Cannot send an empty text reply.")
        payload = {"msgtype": "text", "text": {"content": content}}
    if at_block:
        payload["at"] = at_block
    return payload


def _build_standalone_payload(segment: MessageSegment) -> dict[str, Any]:
    if isinstance(segment, Link):
        return {"msgtype": "link", "link": segment.to_payload()}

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


async def send_standalone(bot: Bot, event: MessageEvent, segment: Attachment | TemplateCard) -> Any:
    """Deliver media or a template card outside the session webhook."""
    kind, target = _resolve_delivery_target(event)
    if isinstance(segment, Attachment):
        if kind == "group":
            return await bot.send_group_message(target, segment)
        return await bot.send_private_message([target], segment)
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
