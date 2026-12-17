"""Connect configured DingTalk bots to the NoneBot lifecycle."""

from functools import partial
from typing import Any
from typing_extensions import override

from nonebot.drivers import Driver, HTTPClientMixin, WebSocketClientMixin
from nonebot.exception import ApiNotAvailable
from nonebot.message import handle_event

from nonebot import get_plugin_config
from nonebot.adapters import Adapter as BaseAdapter
from nonebot.adapters import Bot as BaseBot

from .bot import Bot
from .config import Config
from .event import parse_event
from .internal.endpoints import ENDPOINT_HANDLERS
from .internal.protocol import FrameType, StreamFrame, StreamTopic
from .internal.stream import StreamClient
from .utils import log


class Adapter(BaseAdapter):
    """DingTalk Stream adapter."""

    @classmethod
    @override
    def get_name(cls) -> str:
        return "dingtalk"

    @override
    def __init__(self, driver: Driver) -> None:
        super().__init__(driver)
        if not isinstance(driver, HTTPClientMixin) or not isinstance(driver, WebSocketClientMixin):
            raise TypeError(
                "DingTalk Adapter requires HTTPClientMixin and WebSocketClientMixin "
                "(e.g. DRIVER=~httpx+~websockets or DRIVER=~aiohttp)."
            )

        self.dingtalk_config = get_plugin_config(Config)
        self.on_ready(self._startup)

    def _build_subscriptions(self) -> list[dict[str, str]]:
        return [
            {"type": FrameType.CALLBACK, "topic": StreamTopic.BOT_MESSAGE},
            {"type": FrameType.CALLBACK, "topic": StreamTopic.CARD_CALLBACK},
            *(
                {"type": FrameType.EVENT, "topic": pattern}
                for pattern in self.dingtalk_config.dingtalk_event_subscriptions
            ),
        ]

    async def _startup(self) -> None:
        for bot_config in self.dingtalk_config.dingtalk_bots:
            bot = Bot(self, bot_config)
            self.driver.task_group.start_soon(self._run_stream_client, bot, name=f"dingtalk:{bot.self_id}")

    async def _run_stream_client(self, bot: Bot) -> None:
        client = StreamClient(
            http=self.driver,
            websocket=self.driver,
            client_id=bot.bot_config.client_id,
            client_secret=bot.bot_config.client_secret.get_secret_value(),
            subscriptions=self._build_subscriptions(),
            on_frame=partial(self._dispatch_frame, bot),
            on_connect=partial(self.bot_connect, bot),
            on_disconnect=partial(self.bot_disconnect, bot),
            request_timeout=self.dingtalk_config.dingtalk_request_timeout,
        )
        await client.run()

    async def _dispatch_frame(self, bot: Bot, frame: StreamFrame) -> None:
        try:
            event = parse_event(frame, bot.self_id)
        except ValueError as exc:
            log("WARNING", f"Invalid {frame.type} {frame.message_id!r}: {exc}")
            return
        if event is None:
            log("WARNING", f"Unhandled {frame.type} topic {frame.topic!r}.")
            return
        self.driver.task_group.start_soon(handle_event, bot, event)

    @override
    async def _call_api(self, bot: BaseBot, api: str, **data: Any) -> Any:
        if not isinstance(bot, Bot):
            raise ApiNotAvailable("dingtalk", api)
        handler = ENDPOINT_HANDLERS.get(api)
        if handler is None:
            raise ApiNotAvailable("dingtalk", api)
        return await handler(self, bot, data)


__all__ = ["Adapter"]
