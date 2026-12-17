"""Session replies, proactive messages, read status, recalls and DING."""

from typing import TYPE_CHECKING, Any

from nonebot.drivers import Request
from yarl import URL

from nonebot.adapters.dingtalk.exception import DingTalkProtocolError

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


async def send_proactive_message(adapter: "Adapter", bot: "Bot", data: dict[str, Any]) -> Any:
    """Send a group or private message."""
    group = data.get("group_id")
    target = validate_proactive_target(group, data.get("user_ids"))
    path = "/v1.0/robot/groupMessages/send" if group is not None else "/v1.0/robot/oToMessages/batchSend"
    body: dict[str, Any] = {
        **target,
        "robotCode": bot.self_id,
        "msgKey": require_text_param(data.get("msg_key"), "msg_key"),
        "msgParam": encode_json_param(data.get("msg_param"), "msg_param", _MSG_PARAM_LIMIT),
    }
    cool_app_code = data.get("cool_app_code")
    if cool_app_code is not None:
        body["coolAppCode"] = require_text_param(cool_app_code, "cool_app_code")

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
                data.get("process_query_keys"),
                "process_query_keys",
                maximum=_RECALL_LIMIT,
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
                data.get("process_query_keys"),
                "process_query_keys",
                maximum=_RECALL_LIMIT,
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
