"""Manage a single Stream connection, acknowledgments and reconnects."""

from collections.abc import Awaitable, Callable, Sequence
import secrets
import socket

import anyio
from nonebot.drivers import (
    HTTPClientMixin,
    Request,
    Timeout,
    WebSocket,
    WebSocketClientMixin,
)
from nonebot.exception import WebSocketClosed

from nonebot.adapters.dingtalk.exception import DingTalkProtocolError, NetworkFailure
from nonebot.adapters.dingtalk.utils import DeduplicationCache, log

from .protocol import (
    OPEN_CONNECTION_PATH,
    FrameType,
    StreamFrame,
    StreamTopic,
    build_handshake_payload,
    decode_frame,
    parse_connection_url,
)

FrameHandler = Callable[[StreamFrame], Awaitable[None]]

_API_BASE = "https://api.dingtalk.com"
_MAX_RECONNECT_DELAY = 30.0


def _detect_local_ip() -> str | None:
    """Detect the outbound local IP without transmitting packets."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("223.5.5.5", 80))
        return sock.getsockname()[0]
    except OSError:
        return None
    finally:
        sock.close()


class StreamClient:
    """A Stream connection for one bot."""

    def __init__(
        self,
        *,
        http: HTTPClientMixin,
        websocket: WebSocketClientMixin,
        client_id: str,
        client_secret: str,
        subscriptions: Sequence[dict[str, str]],
        on_frame: FrameHandler,
        messages: dict[str, str],
        on_connect: Callable[[], None] | None = None,
        on_disconnect: Callable[[], None] | None = None,
        local_ip: str | None = None,
        request_timeout: float = 30.0,
        seen: DeduplicationCache | None = None,
    ) -> None:
        self._http = http
        self._websocket = websocket
        self._client_id = client_id
        self._client_secret = client_secret
        self._subscriptions = [dict(item) for item in subscriptions]
        self._messages = messages
        self._on_frame = on_frame
        self._on_connect = on_connect
        self._on_disconnect = on_disconnect
        self._local_ip = local_ip or _detect_local_ip()
        self._request_timeout = request_timeout
        self._seen = seen if seen is not None else DeduplicationCache()

    async def run(self) -> None:
        """Reconnect immediately on system disconnect and back off after failures."""
        delay = 1.0
        while True:
            try:
                url = await self._request_connection_url()
                timeout = Timeout(total=None, connect=self._request_timeout, close=10)
                async with self._websocket.websocket(Request("GET", url, timeout=timeout)) as ws:
                    if self._on_connect is not None:
                        self._on_connect()
                    try:
                        delay = 1.0
                        await self._receive_loop(ws)
                    finally:
                        if self._on_disconnect is not None:
                            self._on_disconnect()
                # Tickets are single-use. Reconnect with a fresh handshake.
                continue
            except WebSocketClosed as exc:
                log("WARNING", self._messages["closed"].format(bot=self._client_id, code=exc.code))
            except NetworkFailure as exc:
                log("WARNING", self._messages["handshake"].format(bot=self._client_id, error=exc))
            except Exception as exc:
                log(
                    "WARNING",
                    self._messages["error"].format(bot=self._client_id),
                    exception=exc,
                )
            await anyio.sleep(delay + secrets.randbelow(500) / 1000)
            delay = min(delay * 2, _MAX_RECONNECT_DELAY)

    async def _request_connection_url(self) -> str:
        response = await self._http.request(
            Request(
                "POST",
                f"{_API_BASE}{OPEN_CONNECTION_PATH}",
                json=build_handshake_payload(
                    self._client_id,
                    self._client_secret,
                    self._subscriptions,
                    local_ip=self._local_ip,
                ),
                timeout=self._request_timeout,
            )
        )
        if response.status_code != 200:
            raise NetworkFailure.from_response(OPEN_CONNECTION_PATH, response)
        return parse_connection_url(response.content or b"")

    async def _receive_loop(self, ws: WebSocket) -> None:
        while True:
            raw = await ws.receive()
            try:
                frame = decode_frame(raw)
            except DingTalkProtocolError as exc:
                log("WARNING", self._messages["malformed"].format(error=exc))
                continue

            if frame.type == FrameType.SYSTEM:
                if frame.topic == StreamTopic.PING:
                    if frame.message_id:
                        await ws.send_text(frame.build_ack())
                elif frame.topic == StreamTopic.DISCONNECT:
                    return
                continue

            if frame.type not in (FrameType.CALLBACK, FrameType.EVENT):
                log("WARNING", self._messages["unknown"].format(kind=frame.type))
                continue

            if not self._is_subscribed(frame):
                log("WARNING", self._messages["unsubscribed"].format(topic=frame.topic))
                if frame.message_id:
                    await ws.send_text(frame.build_ack(code=404))
                continue

            # Acknowledge before deduplication and dispatch (2s for cards, 3s otherwise).
            if frame.message_id:
                await ws.send_text(frame.build_ack())

            key = frame.dedupe_key
            if key is not None and self._seen.check_and_record(key):
                continue
            await self._on_frame(frame)

    def _is_subscribed(self, frame: StreamFrame) -> bool:
        return any(
            item["type"] == frame.type and (item["topic"] == "*" or item["topic"] == frame.topic)
            for item in self._subscriptions
        )
