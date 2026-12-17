"""Map NoneBot API names to DingTalk endpoint handlers."""

from . import card, media, message, robot
from ._base import EndpointHandler

ENDPOINT_HANDLERS: dict[str, EndpointHandler] = {
    "send": message.send_reply,
    "send_message": message.send_proactive_message,
    "query_group_read": message.query_group_read,
    "query_private_read": message.query_private_read,
    "recall_group_messages": message.recall_group_messages,
    "recall_private_messages": message.recall_private_messages,
    "send_ding": message.send_ding,
    "recall_ding": message.recall_ding,
    "create_template_card": card.create,
    "update_template_card": card.update,
    "upload_media": media.upload,
    "get_file_download_url": media.get_file_url,
    "download_file": media.download_bytes,
    "download_file_to_path": media.download_to_path,
    "query_group_robots": robot.query_group_robots,
    "set_plugins": robot.set_plugins,
    "query_plugins": robot.query_plugins,
    "clear_plugins": robot.clear_plugins,
}

__all__ = ["ENDPOINT_HANDLERS", "EndpointHandler"]
