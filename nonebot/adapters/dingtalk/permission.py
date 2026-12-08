"""钉钉内置场景权限。"""

from nonebot.permission import Permission

from nonebot.adapters import Event

from .event import ConversationEvent, GroupMessageEvent, PrivateMessageEvent


async def _private(event: Event) -> bool:
    return isinstance(event, PrivateMessageEvent)


async def _group(event: Event) -> bool:
    return isinstance(event, GroupMessageEvent)


async def _group_admin(event: Event) -> bool:
    return isinstance(event, GroupMessageEvent) and event.sender.is_admin is True


async def _group_member(event: Event) -> bool:
    return isinstance(event, ConversationEvent) and event.sender.identity == "internal"


async def _external(event: Event) -> bool:
    return isinstance(event, ConversationEvent) and event.sender.identity == "external"


PRIVATE: Permission = Permission(_private)
GROUP: Permission = Permission(_group)
GROUP_ADMIN: Permission = Permission(_group_admin)
GROUP_MEMBER: Permission = Permission(_group_member)
EXTERNAL: Permission = Permission(_external)

__all__ = ["EXTERNAL", "GROUP", "GROUP_ADMIN", "GROUP_MEMBER", "PRIVATE"]
