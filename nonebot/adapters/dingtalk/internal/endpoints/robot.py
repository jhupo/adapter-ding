"""Group robots and shortcuts."""

from typing import TYPE_CHECKING, Any

from nonebot.adapters.dingtalk.exception import DingTalkProtocolError

from ._base import request_json, require_text_param

if TYPE_CHECKING:
    from nonebot.adapters.dingtalk.adapter import Adapter
    from nonebot.adapters.dingtalk.bot import Bot

GROUP_ROBOTS_PATH = "/v1.0/robot/groups/robots/query"
PLUGINS_SET_PATH = "/v1.0/robot/plugins/set"
PLUGINS_QUERY_PATH = "/v1.0/robot/plugins/query"
PLUGINS_CLEAR_PATH = "/v1.0/robot/plugins/clear"


async def query_group_robots(adapter: "Adapter", bot: "Bot", data: dict[str, Any]) -> Any:
    """List robots in a group."""
    receipt = await request_json(
        adapter,
        GROUP_ROBOTS_PATH,
        {"openConversationId": require_text_param(data.get("open_conversation_id"), "open_conversation_id")},
        token=await bot.get_access_token(),
    )
    if not isinstance(receipt.get("chatbotInstanceVOList"), list):
        raise DingTalkProtocolError("DingTalk group robots receipt has no chatbotInstanceVOList.")
    return receipt


async def set_plugins(adapter: "Adapter", bot: "Bot", data: dict[str, Any]) -> Any:
    """Set robot shortcuts."""
    plugin_info_list = data.get("plugin_info_list")
    if not isinstance(plugin_info_list, (list, tuple)) or not all(isinstance(item, dict) for item in plugin_info_list):
        raise ValueError("plugin_info_list must be a sequence of objects.")
    return await request_json(
        adapter,
        PLUGINS_SET_PATH,
        {"pluginInfoList": list(plugin_info_list)},
        token=await bot.get_access_token(),
    )


async def query_plugins(adapter: "Adapter", bot: "Bot", data: dict[str, Any]) -> Any:
    """List robot shortcuts."""
    return await request_json(adapter, PLUGINS_QUERY_PATH, {}, token=await bot.get_access_token())


async def clear_plugins(adapter: "Adapter", bot: "Bot", data: dict[str, Any]) -> Any:
    """Clear robot shortcuts."""
    return await request_json(adapter, PLUGINS_CLEAR_PATH, {}, token=await bot.get_access_token())
