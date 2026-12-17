"""Session replies, proactive messages, read status, recalls and DING."""

from typing import TYPE_CHECKING, Any

from nonebot.drivers import Request
from yarl import URL

from nonebot.adapters.dingtalk.exception import DingTalkProtocolError
from nonebot.adapters.dingtalk.media import MediaType
from nonebot.adapters.dingtalk.message import (
    ActionCard,
    Audio,
    File,
    Image,
    Link,
    Markdown,
    MediaSource,
    Message,
    MessageSegment,
    Text,
    Video,
)

from ._base import (
    encode_json_param,
    parse_errcode_receipt,
    request_json,
    require_id_list,
    require_text,
    require_text_param,
    validate_proactive_target,
)

if TYPE_CHECKING:
    from nonebot.adapters.dingtalk.adapter import Adapter
    from nonebot.adapters.dingtalk.bot import Bot

_WEBHOOK_HOST = "oapi.dingtalk.com"
_MSG_PARAM_LIMIT = 15000
_RECALL_LIMIT = 20
_DING_APP_LIMIT = 200
_DING_PHONE_LIMIT = 20


async def send_reply(adapter: "Adapter", bot: "Bot", data: dict[str, Any]) -> Any:
    """Reply via the session webhook."""
    url = URL(data["webhook"])
    if url.scheme != "https" or url.host != _WEBHOOK_HOST or url.user is not None or url.port != 443:
        raise ValueError("Invalid DingTalk session webhook URL.")
    response = await adapter.request(
        Request(
            "POST",
            url,
            json=data["payload"],
            timeout=adapter.dingtalk_config.dingtalk_request_timeout,
        )
    )
    return parse_errcode_receipt(response, label="reply")


async def _media_id(bot: "Bot", source: MediaSource, filename: str, media_type: MediaType) -> str:
    if isinstance(source, str):
        return source
    return await bot.upload_media(source, filename, media_type=media_type)


async def _proactive_payload(bot: "Bot", message: str | Message | MessageSegment) -> tuple[str, dict[str, Any]]:
    if isinstance(message, Message):
        if len(message) == 1:
            message = message[0]
        elif all(part.is_text() for part in message):
            message = str(message)
        else:
            raise ValueError("Send each proactive message separately.")
    if isinstance(message, (str, Text)):
        return "sampleText", {"content": require_text_param(str(message), "content")}
    if isinstance(message, Markdown):
        return "sampleMarkdown", message.data
    if isinstance(message, Link):
        return "sampleLink", message.to_payload()
    if isinstance(message, ActionCard):
        return ("sampleActionCard2" if message.data["buttons"] else "sampleActionCard"), message.to_payload()
    if not isinstance(message, (File, Image, Audio, Video)) or not message.is_outbound:
        raise ValueError("Unsupported proactive message or missing media source.")
    data = message.data
    source = data["source"]
    if isinstance(message, File):
        media_id = await _media_id(bot, source, data["name"], "file")
        return "sampleFile", {"mediaId": media_id, "fileName": data["name"], "fileType": data["file_type"]}
    if isinstance(message, Image):
        return "sampleImageMsg", {"photoURL": await _media_id(bot, source, message.name or "image.png", "image")}
    if isinstance(message, Audio):
        media_id = await _media_id(bot, source, message.name or "audio.mp3", "voice")
        return "sampleAudio", {"mediaId": media_id, "duration": str(data["duration"])}
    video_type = data["video_type"] or "mp4"
    params: dict[str, Any] = {
        "videoMediaId": await _media_id(bot, source, message.name or f"video.{video_type}", "video"),
        "videoType": video_type,
        "duration": str(data["duration"]),
    }
    if data["cover"] is not None:
        params["picMediaId"] = await _media_id(bot, data["cover"], "cover.png", "image")
    return "sampleVideo", params


async def send_proactive_message(adapter: "Adapter", bot: "Bot", data: dict[str, Any]) -> Any:
    """Send a group or private message."""
    group = data.get("group_id")
    target = validate_proactive_target(group, data.get("user_ids"))
    path = "/v1.0/robot/groupMessages/send" if group is not None else "/v1.0/robot/oToMessages/batchSend"
    body: dict[str, Any] = {**target, "robotCode": bot.self_id}
    if (cool_app_code := data.get("cool_app_code")) is not None:
        body["coolAppCode"] = require_text_param(cool_app_code, "cool_app_code")
    if "message" in data:
        if "msg_key" in data or "msg_param" in data:
            raise ValueError("Use either message or msg_key and msg_param.")
        key, params = await _proactive_payload(bot, data["message"])
    else:
        key = require_text_param(data.get("msg_key"), "msg_key")
        params = data.get("msg_param")
    body["msgKey"] = key
    body["msgParam"] = encode_json_param(params, "msg_param", _MSG_PARAM_LIMIT)

    receipt = await request_json(adapter, path, body, token=await bot.get_access_token())
    query_key = receipt.get("processQueryKey")
    has_rejected = group is None and any(
        isinstance(receipt.get(field), list) and receipt[field]
        for field in ("invalidStaffIdList", "flowControlledStaffIdList")
    )
    if not ((isinstance(query_key, str) and query_key.strip()) or has_rejected):
        raise DingTalkProtocolError("Invalid DingTalk proactive message receipt.")
    return receipt


async def query_group_read(adapter: "Adapter", bot: "Bot", data: dict[str, Any]) -> Any:
    """Query group read status."""
    max_results = int(data.get("max_results", 100))
    if not 1 <= max_results <= 100:
        raise ValueError("max_results must be between 1 and 100.")
    body: dict[str, Any] = {
        "openConversationId": require_text_param(data.get("open_conversation_id"), "open_conversation_id"),
        "processQueryKey": require_text_param(data.get("process_query_key"), "process_query_key"),
        "maxResults": max_results,
    }
    next_token = data.get("next_token")
    if next_token is not None:
        body["nextToken"] = require_text_param(next_token, "next_token")
    return await request_json(
        adapter,
        "/v1.0/robot/groupMessages/query",
        body,
        token=await bot.get_access_token(),
    )


async def query_private_read(adapter: "Adapter", bot: "Bot", data: dict[str, Any]) -> Any:
    """Query private read status."""
    return await request_json(
        adapter,
        "/v1.0/robot/oToMessages/readStatus",
        None,
        token=await bot.get_access_token(),
        method="GET",
        query={"processQueryKey": require_text_param(data.get("process_query_key"), "process_query_key")},
    )


async def recall_group_messages(adapter: "Adapter", bot: "Bot", data: dict[str, Any]) -> Any:
    """Recall group messages."""
    return await request_json(
        adapter,
        "/v1.0/robot/groupMessages/recall",
        {
            "openConversationId": require_text_param(data.get("open_conversation_id"), "open_conversation_id"),
            "processQueryKeys": require_id_list(
                data.get("process_query_keys"), "process_query_keys", maximum=_RECALL_LIMIT
            ),
        },
        token=await bot.get_access_token(),
    )


async def recall_private_messages(adapter: "Adapter", bot: "Bot", data: dict[str, Any]) -> Any:
    """Recall private messages."""
    return await request_json(
        adapter,
        "/v1.0/robot/otoMessages/batchRecall",
        {
            "processQueryKeys": require_id_list(
                data.get("process_query_keys"), "process_query_keys", maximum=_RECALL_LIMIT
            )
        },
        token=await bot.get_access_token(),
    )


async def send_ding(adapter: "Adapter", bot: "Bot", data: dict[str, Any]) -> Any:
    """Send a DING notification."""
    remind_type = int(data.get("remind_type", 1))
    if remind_type not in (1, 2, 3):
        raise ValueError("remind_type must be 1, 2 or 3.")
    limit = _DING_APP_LIMIT if remind_type == 1 else _DING_PHONE_LIMIT
    body: dict[str, Any] = {
        "robotCode": bot.self_id,
        "content": require_text_param(data.get("content"), "content"),
        "receiverUserIds": require_id_list(data.get("receiver_user_ids"), "receiver_user_ids", maximum=limit),
        "remindType": remind_type,
    }
    call_voice = data.get("call_voice")
    if call_voice is not None:
        body["callVoice"] = require_text_param(call_voice, "call_voice")
    receipt = await request_json(adapter, "/v1.0/robot/ding/send", body, token=await bot.get_access_token())
    require_text(receipt, "openDingId", "DING send")
    return receipt


async def recall_ding(adapter: "Adapter", bot: "Bot", data: dict[str, Any]) -> Any:
    """Recall a DING notification."""
    return await request_json(
        adapter,
        "/v1.0/robot/ding/recall",
        {
            "robotCode": bot.self_id,
            "openDingId": require_text_param(data.get("open_ding_id"), "open_ding_id"),
        },
        token=await bot.get_access_token(),
    )
