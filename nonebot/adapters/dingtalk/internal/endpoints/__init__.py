"""钉钉开放平台 HTTP 接口处理器汇总。"""

from . import card, media, message, robot
from ._base import EndpointHandler

ENDPOINT_HANDLERS: dict[str, EndpointHandler] = {
    # 会话回复与主动发送
    "send": message.send,
    "send_message": message.send_message,
    # 已读查询与撤回
    "query_group_read": message.query_group_read,
    "query_private_read": message.query_private_read,
    "recall_group_messages": message.recall_group_messages,
    "recall_private_messages": message.recall_private_messages,
    # DING
    "send_ding": message.send_ding,
    "recall_ding": message.recall_ding,
    # 模板卡片
    "create_template_card": card.create,
    "update_template_card": card.update,
    # 媒体
    "upload_media": media.upload,
    "get_file_url": media.file_url,
    "download_file": media.download,
    "download_file_to": media.download_to,
    # 机器人管理
    "query_group_robots": robot.query_group_robots,
    "set_plugins": robot.set_plugins,
    "query_plugins": robot.query_plugins,
    "clear_plugins": robot.clear_plugins,
}

__all__ = ["ENDPOINT_HANDLERS", "EndpointHandler"]
