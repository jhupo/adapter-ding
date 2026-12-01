"""Connect each configured bot to the NoneBot2 event lifecycle."""

import json
import secrets
from typing import Any
from typing_extensions import override
from uuid import uuid4

import anyio
from nonebot.drivers import (
    Driver,
    HTTPClientMixin,
    Request,
    Timeout,
    WebSocket,
    WebSocketClientMixin,
)
from nonebot.exception import ApiNotAvailable, WebSocketClosed
from nonebot.message import handle_event
from yarl import URL

from nonebot import get_plugin_config
from nonebot.adapters import Adapter as BaseAdapter
from nonebot.adapters import Bot as BaseBot

from .bot import Bot
from .config import Config
from .event import parse_event
from .exception import NetworkFailure, ReplyRejected, StreamProtocolError
from .models.payload import OPEN_CONNECTION_PATH, FrameType, StreamProtocol, StreamTopic
from .utils import DedupeRing, log

REQUEST_TIMEOUT = 30.0


class Adapter(BaseAdapter):
    """Native asynchronous DingTalk Stream protocol adapter for NoneBot2."""

    @classmethod
    @override
    def get_name(cls) -> str:
        return "dingtalk"

    @override
    def __init__(self, driver: Driver) -> None:
        super().__init__(driver)
        if not isinstance(driver, HTTPClientMixin) or not isinstance(
            driver, WebSocketClientMixin
        ):
            raise TypeError(
                "DingTalk Adapter requires HTTPClientMixin and WebSocketClientMixin "
                "(e.g. DRIVER=~httpx+~websockets or DRIVER=~aiohttp)."
            )

        self.dingtalk_config = get_plugin_config(Config)
        self.on_ready(self._startup)

    async def _startup(self) -> None:
        for info in self.dingtalk_config.dingtalk_bots:
            bot = Bot(self, info)
            self.driver.task_group.start_soon(
                self._run, bot, name=f"dingtalk:{bot.self_id}"
            )

    async def _run(self, bot: Bot) -> None:
        protocol = StreamProtocol(bot.info)
        seen = DedupeRing()
        delay = 1
        while True:
            try:
                response = await self.request(
                    Request(
                        "POST",
                        f"https://api.dingtalk.com{OPEN_CONNECTION_PATH}",
                        json=protocol.handshake(),
                        timeout=REQUEST_TIMEOUT,
                    )
                )
                if response.status_code != 200 or not response.content:
                    raise StreamProtocolError(
                        f"Handshake failed (HTTP {response.status_code})"
                    )
                url = protocol.connection_url(response.content)
                timeout = Timeout(total=None, connect=REQUEST_TIMEOUT, close=10)
                async with self.websocket(Request("GET", url, timeout=timeout)) as ws:
                    self.bot_connect(bot)
                    try:
                        delay = 1
                        await self._receive(bot, ws, seen)
                    finally:
                        self.bot_disconnect(bot)
                # SYSTEM disconnect requests an immediate reconnect with a fresh ticket.
                continue
            except WebSocketClosed as exc:
                log("WARNING", f"Stream closed for {bot.self_id} (code={exc.code})")
            except Exception as exc:
                log("WARNING", f"Stream error for {bot.self_id}: {type(exc).__name__}")
            await anyio.sleep(delay + secrets.randbelow(500) / 1000)
            delay = min(delay * 2, 30)

    async def _receive(self, bot: Bot, ws: WebSocket, seen: DedupeRing) -> None:
        while True:
            frame = StreamProtocol.decode(await ws.receive())
            if frame.type == FrameType.SYSTEM:
                if frame.topic == StreamTopic.PING:
                    await ws.send_text(frame.ack())
                elif frame.topic == StreamTopic.DISCONNECT:
                    return
            elif frame.type in (FrameType.CALLBACK, FrameType.EVENT):
                if frame.type == FrameType.CALLBACK and frame.message_id:
                    await ws.send_text(frame.ack())
                try:
                    event = parse_event(frame, bot.self_id)
                except ValueError:
                    log("WARNING", f"Invalid {frame.type} {frame.message_id!r}")
                    if frame.type == FrameType.EVENT and frame.message_id:
                        await ws.send_text(frame.ack(retry=True))
                    continue
                if event is not None and not (
                    frame.dedupe_key and seen.seen_or_record(frame.dedupe_key)
                ):
                    self.driver.task_group.start_soon(handle_event, bot, event)
                if frame.type == FrameType.EVENT and frame.message_id:
                    await ws.send_text(frame.ack())

    @override
    async def _call_api(self, bot: BaseBot, api: str, **data: Any) -> Any:
        if api == "update_card" and isinstance(bot, Bot):
            receipt = await self.request_json(
                "/v1.0/card/ai/instances/update",
                {
                    "outTrackId": data["out_track_id"],
                    "outUpdateId": data["out_update_id"],
                    "flowStatus": data["flow_status"],
                    "a2uiMessages": [
                        json.dumps(msg, ensure_ascii=False) for msg in data["messages"]
                    ],
                },
                method="PUT",
                token=await bot.access_token(),
            )
            if receipt.get("success") is not True:
                raise NetworkFailure("DingTalk did not confirm the card update.")
            return receipt
        if api == "send_card" and isinstance(bot, Bot):
            target = data["target"]
            model = (
                "imGroupOpenDeliverModel"
                if target.startswith("im_group.")
                else "imRobotOpenDeliverModel"
            )
            receipt = await self.request_json(
                "/v1.0/card/ai/instances/createAndDeliver",
                {
                    "outTrackId": uuid4().hex,
                    "openSpaceId": f"dtv1.card//{target}",
                    model: {"robotCode": bot.self_id},
                    "userIdType": 1,
                    "protocolVersion": "1.0",
                    "flowStatus": data["flow_status"],
                    "callbackType": "STREAM",
                    "summary": data["summary"],
                    "a2uiMessages": [
                        json.dumps(msg, ensure_ascii=False) for msg in data["messages"]
                    ],
                    "a2uiAnnotations": data["annotations"],
                },
                token=await bot.access_token(),
            )
            result = receipt.get("result")
            deliveries = (
                result.get("deliverResults") if isinstance(result, dict) else None
            )
            if (
                receipt.get("success") is not True
                or not isinstance(deliveries, list)
                or not deliveries
                or not all(
                    isinstance(item, dict) and item.get("success") is True
                    for item in deliveries
                )
            ):
                raise NetworkFailure("DingTalk did not confirm card delivery.")
            return receipt
        if api != "send" or not isinstance(bot, Bot):
            raise ApiNotAvailable("dingtalk", api)
        url = URL(data["webhook"])
        if (
            url.scheme != "https"
            or url.host != "oapi.dingtalk.com"
            or url.user is not None
            or url.port != 443
        ):
            raise ValueError("Invalid DingTalk session webhook URL.")
        content = data["content"]
        response = await self.request(
            Request(
                "POST",
                url,
                json={"msgtype": "text", "text": {"content": content}},
                timeout=REQUEST_TIMEOUT,
            )
        )
        if not 200 <= response.status_code < 300:
            raise NetworkFailure(
                f"DingTalk reply failed (HTTP {response.status_code})."
            )
        try:
            receipt = json.loads(response.content or b"null")
        except (UnicodeDecodeError, ValueError) as exc:
            raise StreamProtocolError("Invalid DingTalk reply receipt.") from exc
        if not isinstance(receipt, dict) or "errcode" not in receipt:
            raise StreamProtocolError("Invalid DingTalk reply receipt.")
        if receipt["errcode"] != 0:
            raise ReplyRejected(receipt["errcode"])
        return receipt

    async def request_json(
        self,
        path: str,
        body: dict[str, Any],
        *,
        token: str | None = None,
        method: str = "POST",
    ) -> dict[str, Any]:
        response = await self.request(
            Request(
                method,
                f"https://api.dingtalk.com{path}",
                headers={"x-acs-dingtalk-access-token": token} if token else {},
                json=body,
                timeout=REQUEST_TIMEOUT,
            )
        )
        if not 200 <= response.status_code < 300:
            raise NetworkFailure(
                f"DingTalk {path} failed (HTTP {response.status_code})."
            )
        try:
            result = json.loads(response.content or b"null")
        except (UnicodeDecodeError, ValueError) as exc:
            raise StreamProtocolError(f"Invalid response from {path}.") from exc
        if not isinstance(result, dict):
            raise StreamProtocolError(f"Invalid response from {path}.")
        return result


__all__ = ["Adapter"]
