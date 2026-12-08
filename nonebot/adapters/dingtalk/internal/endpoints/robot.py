"""机器人管理接口处理器：群内机器人列表与快捷入口。"""

from typing import TYPE_CHECKING, Any

from nonebot.adapters.dingtalk.exception import StreamProtocolError

from ._base import request_json

if TYPE_CHECKING:
    from nonebot.adapters.dingtalk.adapter import Adapter
    from nonebot.adapters.dingtalk.bot import Bot

GROUP_ROBOTS_PATH = "/v1.0/robot/groups/robots/query"
PLUGINS_SET_PATH = "/v1.0/robot/plugins/set"
PLUGINS_QUERY_PATH = "/v1.0/robot/plugins/query"
PLUGINS_CLEAR_PATH = "/v1.0/robot/plugins/clear"


def _require_text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a non-empty string.")
    return value


async def query_group_robots(
    adapter: "Adapter", bot: "Bot", data: dict[str, Any]
) -> Any:
    """查询群内的机器人实例列表。"""
    receipt = await request_json(
        adapter,
        GROUP_ROBOTS_PATH,
        {
            "openConversationId": _require_text(
                data.get("open_conversation_id"), "open_conversation_id"
            )
        },
        token=await bot.access_token(),
    )
    if not isinstance(receipt.get("chatbotInstanceVOList"), list):
        raise StreamProtocolError(
            "DingTalk group robots receipt has no chatbotInstanceVOList."
        )
    return receipt


async def set_plugins(adapter: "Adapter", bot: "Bot", data: dict[str, Any]) -> Any:
    """设置机器人快捷入口。"""
    plugin_info_list = data.get("plugin_info_list")
    if not isinstance(plugin_info_list, (list, tuple)) or not all(
        isinstance(item, dict) for item in plugin_info_list
    ):
        raise ValueError("plugin_info_list must be a sequence of objects.")
    return await request_json(
        adapter,
        PLUGINS_SET_PATH,
        {"pluginInfoList": list(plugin_info_list)},
        token=await bot.access_token(),
    )


async def query_plugins(adapter: "Adapter", bot: "Bot", data: dict[str, Any]) -> Any:
    """查询机器人快捷入口。"""
    return await request_json(
        adapter, PLUGINS_QUERY_PATH, {}, token=await bot.access_token()
    )


async def clear_plugins(adapter: "Adapter", bot: "Bot", data: dict[str, Any]) -> Any:
    """清空机器人快捷入口。"""
    return await request_json(
        adapter, PLUGINS_CLEAR_PATH, {}, token=await bot.access_token()
    )
