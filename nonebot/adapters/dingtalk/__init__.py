"""DingTalk Stream adapter for NoneBot2."""

from .adapter import Adapter as Adapter
from .bot import Bot as Bot
from .event import CardCallbackEvent as CardCallbackEvent
from .event import Event as Event
from .event import GroupMessageEvent as GroupMessageEvent
from .event import MessageEvent as MessageEvent
from .event import NoticeEvent as NoticeEvent
from .event import PrivateMessageEvent as PrivateMessageEvent
from .event import SubscriptionEvent as SubscriptionEvent
from .exception import ApiRejected as ApiRejected
from .exception import CardDeliveryError as CardDeliveryError
from .exception import DingTalkProtocolError as DingTalkProtocolError
from .exception import LegacyApiRejected as LegacyApiRejected
from .exception import NetworkFailure as NetworkFailure
from .message import Message as Message
from .message import MessageSegment as MessageSegment
from .permission import EXTERNAL as EXTERNAL
from .permission import GROUP as GROUP
from .permission import GROUP_ADMIN as GROUP_ADMIN
from .permission import INTERNAL as INTERNAL
from .permission import PRIVATE as PRIVATE
