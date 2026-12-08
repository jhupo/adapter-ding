"""消息相关接口处理器：会话回复、主动发送、已读查询、撤回与 DING。"""

import json
from typing import TYPE_CHECKING, Any

from nonebot.drivers import Request
from yarl import URL

from nonebot.adapters.dingtalk.exception import StreamProtocolError

from ._base import (
    parse_errcode_receipt,
    request_json,
    require_id_list,
    require_text,
)

if TYPE_CHECKING:
    from nonebot.adapters.dingtalk.adapter import Adapter
    from nonebot.adapters.dingtalk.bot import Bot

_WEBHOOK_HOST = "oapi.dingtalk.com"
_MSG_PARAM_LIMIT = 15000
_RECALL_LIMIT = 20
_DING_APP_LIMIT = 200
_DING_PHONE_LIMIT = 20


def _require_text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a non-empty string.")
    return value


def _encode_msg_param(value: Any) -> str:
    if isinstance(value, str):
        encoded = value
    elif isinstance(value, dict):
        encoded = json.dumps(value, ensure_ascii=False)
    else:
        raise ValueError("msg_param must be a dict or a JSON string.")
    if len(encoded.encode("utf-8")) > _MSG_PARAM_LIMIT:
        raise ValueError(f"msg_param exceeds {_MSG_PARAM_LIMIT} bytes.")
    return encoded


async def send(adapter: "Adapter", bot: "Bot", data: dict[str, Any]) -> Any:
    """通过 sessionWebhook 回复当前会话。"""
    url = URL(data["webhook"])
    if (
        url.scheme != "https"
        or url.host != _WEBHOOK_HOST
        or url.user is not None
        or url.port != 443
    ):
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


async def send_message(adapter: "Adapter", bot: "Bot", data: dict[str, Any]) -> Any:
    """主动发送群聊消息或批量单聊消息。"""
    group = data.get("group_id")
    users = data.get("user_ids")
    if (group is None) == (users is None):
        raise ValueError("Specify exactly one of group_id or user_ids.")
    if group is not None:
        path = "/v1.0/robot/groupMessages/send"
        target: dict[str, Any] = {
            "openConversationId": _require_text(group, "group_id")
        }
        rejected_users = False
    else:
        path = "/v1.0/robot/oToMessages/batchSend"
        target = {"userIds": require_id_list(users, "user_ids", maximum=20)}
        rejected_users = True
    body: dict[str, Any] = {
        **target,
        "robotCode": bot.self_id,
        "msgKey": _require_text(data.get("msg_key"), "msg_key"),
        "msgParam": _encode_msg_param(data.get("msg_param")),
    }
    cool_app_code = data.get("cool_app_code")
    if cool_app_code is not None:
        body["coolAppCode"] = _require_text(cool_app_code, "cool_app_code")

    receipt = await request_json(
        adapter, path, body, token=await bot.access_token()
    )
    query_key = receipt.get("processQueryKey")
    has_rejected = rejected_users and any(
        isinstance(receipt.get(field), list) and receipt[field]
        for field in ("invalidStaffIdList", "flowControlledStaffIdList")
    )
    if not ((isinstance(query_key, str) and query_key.strip()) or has_rejected):
        raise StreamProtocolError("Invalid DingTalk proactive message receipt.")
    return receipt


async def query_group_read(adapter: "Adapter", bot: "Bot", data: dict[str, Any]) -> Any:
    """查询群聊消息已读状态。"""
    max_results = int(data.get("max_results", 100))
    if not 1 <= max_results <= 100:
        raise ValueError("max_results must be between 1 and 100.")
    body: dict[str, Any] = {
        "openConversationId": _require_text(
            data.get("open_conversation_id"), "open_conversation_id"
        ),
        "processQueryKey": _require_text(
            data.get("process_query_key"), "process_query_key"
        ),
        "maxResults": max_results,
    }
    next_token = data.get("next_token")
    if next_token is not None:
        body["nextToken"] = _require_text(next_token, "next_token")
    return await request_json(
        adapter,
        "/v1.0/robot/groupMessages/query",
        body,
        token=await bot.access_token(),
    )


async def query_private_read(
    adapter: "Adapter", bot: "Bot", data: dict[str, Any]
) -> Any:
    """查询单聊消息已读状态（24 小时内有效）。"""
    return await request_json(
        adapter,
        "/v1.0/robot/oToMessages/readStatus",
        None,
        token=await bot.access_token(),
        method="GET",
        query={
            "processQueryKey": _require_text(
                data.get("process_query_key"), "process_query_key"
            )
        },
    )


async def recall_group_messages(
    adapter: "Adapter", bot: "Bot", data: dict[str, Any]
) -> Any:
    """撤回群聊消息（单次最多 20 条）。"""
    return await request_json(
        adapter,
        "/v1.0/robot/groupMessages/recall",
        {
            "openConversationId": _require_text(
                data.get("open_conversation_id"), "open_conversation_id"
            ),
            "processQueryKeys": require_id_list(
                data.get("process_query_keys"),
                "process_query_keys",
                maximum=_RECALL_LIMIT,
            ),
        },
        token=await bot.access_token(),
    )


async def recall_private_messages(
    adapter: "Adapter", bot: "Bot", data: dict[str, Any]
) -> Any:
    """撤回单聊消息（单次最多 20 条，24 小时内有效）。"""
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
        token=await bot.access_token(),
    )


async def send_ding(adapter: "Adapter", bot: "Bot", data: dict[str, Any]) -> Any:
    """发送 DING：应用内最多 200 人，短信/电话最多 20 人。"""
    remind_type = int(data.get("remind_type", 1))
    if remind_type not in (1, 2, 3):
        raise ValueError("remind_type must be 1, 2 or 3.")
    limit = _DING_APP_LIMIT if remind_type == 1 else _DING_PHONE_LIMIT
    body: dict[str, Any] = {
        "robotCode": bot.self_id,
        "content": _require_text(data.get("content"), "content"),
        "receiverUserIds": require_id_list(
            data.get("receiver_user_ids"), "receiver_user_ids", maximum=limit
        ),
        "remindType": remind_type,
    }
    call_voice = data.get("call_voice")
    if call_voice is not None:
        body["callVoice"] = _require_text(call_voice, "call_voice")
    receipt = await request_json(
        adapter, "/v1.0/robot/ding/send", body, token=await bot.access_token()
    )
    require_text(receipt, "openDingId", "DING send")
    return receipt


async def recall_ding(adapter: "Adapter", bot: "Bot", data: dict[str, Any]) -> Any:
    """撤回 DING（须使用发送时的同一 robotCode）。"""
    return await request_json(
        adapter,
        "/v1.0/robot/ding/recall",
        {
            "robotCode": bot.self_id,
            "openDingId": _require_text(data.get("open_ding_id"), "open_ding_id"),
        },
        token=await bot.access_token(),
    )
