"""Connect each configured bot to the NoneBot2 event lifecycle."""

import json
from pathlib import Path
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
from .event import CardCallbackEvent, parse_event
from .exception import NetworkFailure, ReplyRejected, StreamProtocolError
from .media import (
    DEFAULT_CHUNK_SIZE,
    download_bytes,
    download_to_path,
    get_file_download_url,
    upload_media,
)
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
                if response.status_code != 200:
                    raise NetworkFailure.from_response(OPEN_CONNECTION_PATH, response)
                url = protocol.connection_url(response.content or b"")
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
            except NetworkFailure as exc:
                log("WARNING", f"Stream handshake failed for {bot.self_id}: {exc}")
            except Exception as exc:
                log("WARNING", f"Stream error for {bot.self_id}: {type(exc).__name__}")
            await anyio.sleep(delay + secrets.randbelow(500) / 1000)
            delay = min(delay * 2, 30)

    async def _receive(self, bot: Bot, ws: WebSocket, seen: DedupeRing) -> None:
        while True:
            raw = await ws.receive()
            try:
                frame = StreamProtocol.decode(raw)
            except StreamProtocolError:
                log("WARNING", "Discarded malformed Stream frame.")
                continue
            if frame.type == FrameType.SYSTEM:
                if frame.topic == StreamTopic.PING and frame.message_id:
                    await ws.send_text(frame.ack())
                elif frame.topic == StreamTopic.DISCONNECT:
                    return
            elif frame.type in (FrameType.CALLBACK, FrameType.EVENT):
                try:
                    event = parse_event(frame, bot.self_id)
                except ValueError:
                    log("WARNING", f"Invalid {frame.type} {frame.message_id!r}")
                    if frame.message_id:
                        await ws.send_text(frame.ack(retry=True))
                    continue
                key = frame.dedupe_key
                if isinstance(event, CardCallbackEvent) and event.event_id:
                    key = f"card-click:{(event.out_track_id, event.event_id)!r}"
                if event is not None and not (key and seen.seen_or_record(key)):
                    self.driver.task_group.start_soon(handle_event, bot, event)
                if frame.message_id:
                    await ws.send_text(frame.ack())

    @override
    async def _call_api(self, bot: BaseBot, api: str, **data: Any) -> Any:
        if api == "send_message" and isinstance(bot, Bot):
            group = data.get("group_id")
            users = data.get("user_ids")
            if (group is None) == (users is None):
                raise ValueError("Specify exactly one of group_id or user_ids.")
            if group is not None:
                if not isinstance(group, str) or not group.strip():
                    raise ValueError("group_id must be a non-empty conversation ID.")
                path = "/v1.0/robot/groupMessages/send"
                target = {"openConversationId": group}
            else:
                if (
                    not isinstance(users, (list, tuple))
                    or not 1 <= len(users) <= 20
                    or not all(isinstance(user, str) and user.strip() for user in users)
                ):
                    raise ValueError("user_ids must contain 1 to 20 staff IDs.")
                path = "/v1.0/robot/oToMessages/batchSend"
                target = {"userIds": list(users)}
            if (
                not isinstance(data.get("msg_key"), str)
                or not data["msg_key"]
                or not isinstance(data.get("msg_param"), dict)
            ):
                raise ValueError(
                    "Expected a message template key and parameter object."
                )
            receipt = await self.request_json(
                path,
                {
                    **target,
                    "robotCode": bot.self_id,
                    "msgKey": data["msg_key"],
                    "msgParam": json.dumps(data["msg_param"], ensure_ascii=False),
                },
                token=await bot.access_token(),
            )
            query_key = receipt.get("processQueryKey")
            rejected_users = users is not None and any(
                isinstance(receipt.get(field), list) and receipt[field]
                for field in ("invalidStaffIdList", "flowControlledStaffIdList")
            )
            if not (
                (isinstance(query_key, str) and query_key.strip()) or rejected_users
            ):
                raise StreamProtocolError("Invalid DingTalk proactive message receipt.")
            return receipt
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
            kind, _, identifier = target.partition(".")
            if kind not in ("im_group", "im_robot") or not identifier.strip():
                raise ValueError("Invalid DingTalk card delivery target.")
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
            if (
                not isinstance(result.get("outTrackId"), str)
                or not result["outTrackId"]
            ):
                raise StreamProtocolError("Card delivery receipt has no outTrackId.")
            return receipt
        if api == "upload_media" and isinstance(bot, Bot):
            return await upload_media(
                self,
                await bot.access_token(),
                data["data"],
                data["filename"],
                media_type=data.get("media_type", "file"),
                content_type=data.get("content_type"),
            )
        if api == "get_file_url" and isinstance(bot, Bot):
            return await get_file_download_url(
                self,
                bot.self_id,
                await bot.access_token(),
                data["download_code"],
            )
        if api == "download_file" and isinstance(bot, Bot):
            url = await get_file_download_url(
                self,
                bot.self_id,
                await bot.access_token(),
                data["download_code"],
            )
            max_bytes = (
                self.dingtalk_config.dingtalk_max_download_bytes
                if data.get("max_bytes") is None
                else int(data["max_bytes"])
            )
            return await download_bytes(
                self,
                url,
                max_bytes=max_bytes,
                chunk_size=int(data.get("chunk_size", DEFAULT_CHUNK_SIZE)),
            )
        if api == "download_file_to" and isinstance(bot, Bot):
            url = await get_file_download_url(
                self,
                bot.self_id,
                await bot.access_token(),
                data["download_code"],
            )
            max_bytes = int(data.get("max_bytes") or 0)
            return await download_to_path(
                self,
                url,
                Path(data["dest"]),
                max_bytes=max_bytes,
                chunk_size=int(data.get("chunk_size", DEFAULT_CHUNK_SIZE)),
            )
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
        payload = data.get("payload")
        if payload is None:
            payload = {"msgtype": "text", "text": {"content": data["content"]}}
        response = await self.request(
            Request(
                "POST",
                url,
                json=payload,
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
            raise NetworkFailure.from_response(path, response)
        try:
            result = json.loads(response.content or b"null")
        except (UnicodeDecodeError, ValueError) as exc:
            raise StreamProtocolError(f"Invalid response from {path}.") from exc
        if not isinstance(result, dict):
            raise StreamProtocolError(f"Invalid response from {path}.")
        return result


__all__ = ["Adapter"]
