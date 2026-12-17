"""DingTalk conversation and organization permissions."""

from nonebot.permission import Permission

from nonebot.adapters import Event

from .event import ConversationEvent, GroupMessageEvent, PrivateMessageEvent


async def _is_private(event: Event) -> bool:
    return isinstance(event, PrivateMessageEvent)


async def _is_group(event: Event) -> bool:
    return isinstance(event, GroupMessageEvent)


async def _is_group_admin(event: Event) -> bool:
    return isinstance(event, GroupMessageEvent) and event.sender.is_admin is True


async def _is_internal(event: Event) -> bool:
    return isinstance(event, ConversationEvent) and event.sender.identity == "internal"


async def _is_external(event: Event) -> bool:
    return isinstance(event, ConversationEvent) and event.sender.identity == "external"


PRIVATE: Permission = Permission(_is_private)
GROUP: Permission = Permission(_is_group)
GROUP_ADMIN: Permission = Permission(_is_group_admin)
INTERNAL: Permission = Permission(_is_internal)
EXTERNAL: Permission = Permission(_is_external)

__all__ = ["EXTERNAL", "GROUP", "GROUP_ADMIN", "INTERNAL", "PRIVATE"]
