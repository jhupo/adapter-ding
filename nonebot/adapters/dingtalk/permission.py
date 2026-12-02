"""Built-in scene permission helpers for DingTalk events."""

from nonebot.permission import Permission

from nonebot.adapters import Event

from .event import GroupMessageEvent, PrivateMessageEvent


async def _private(event: Event) -> bool:
    return isinstance(event, PrivateMessageEvent)


async def _group(event: Event) -> bool:
    return isinstance(event, GroupMessageEvent)


async def _group_admin(event: Event) -> bool:
    return isinstance(event, GroupMessageEvent) and event.sender.is_admin is True


PRIVATE: Permission = Permission(_private)
GROUP: Permission = Permission(_group)
GROUP_ADMIN: Permission = Permission(_group_admin)

__all__ = ["GROUP", "GROUP_ADMIN", "PRIVATE"]
