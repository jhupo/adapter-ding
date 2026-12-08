"""Tests for Stream wire protocol, ping/pong, 0s disconnect reconnect, and dedupe."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
import json
from typing import Any

import anyio
import anyio.lowlevel
from nonebot.config import Config as NoneBotConfig
from nonebot.config import Env
from nonebot.drivers import (
    Driver,
    HTTPClientMixin,
    HTTPClientSession,
    Request,
    Response,
    WebSocket,
    WebSocketClientMixin,
)
from nonebot.exception import WebSocketClosed
import pytest

import nonebot


class _FakeWebSocket(WebSocket):
    def __init__(self, request: Request, incoming: list[str]) -> None:
        super().__init__(request=request)
        self._incoming = list(incoming)
        self.sent: list[str] = []
        self._closed = False

    @property
    def closed(self) -> bool:
        return self._closed

    async def accept(self) -> None:
        return None

    async def close(self, code: int = 1000, reason: str = "") -> None:
        self._closed = True

    async def receive(self) -> str | bytes:
        if self._incoming:
            await anyio.lowlevel.checkpoint()
            return self._incoming.pop(0)
        self._closed = True
        raise WebSocketClosed(1000, "EOF")

    async def receive_text(self) -> str:
        data = await self.receive()
        return data.decode() if isinstance(data, bytes) else data

    async def receive_bytes(self) -> bytes:
        data = await self.receive()
        return data if isinstance(data, bytes) else data.encode()

    async def send_text(self, data: str) -> None:
        self.sent.append(data)

    async def send_bytes(self, data: bytes) -> None:
        self.sent.append(data.decode("utf-8"))


class _FakeClientDriver(Driver, HTTPClientMixin, WebSocketClientMixin):
    def __init__(
        self, ws_batches: list[list[str]], *, config: NoneBotConfig | None = None
    ) -> None:
        super().__init__(
            Env(),
            config
            or NoneBotConfig(
                dingtalk_bots=[
                    {"DINGTALK_CLIENT_ID": "bot", "DINGTALK_SECRET": "secret"}
                ]
            ),
        )
        self._ws_batches = list(ws_batches)
        self.http_requests: list[Request] = []
        self.opened_ws: list[_FakeWebSocket] = []
        self.reconnected = anyio.Event()

    @property
    def type(self) -> str:
        return "fake"

    @property
    def logger(self) -> Any:
        return None

    def run(self, *args: Any, **kwargs: Any) -> None:
        return None

    async def request(self, setup: Request) -> Response:
        self.http_requests.append(setup)
        if str(setup.url).endswith("/v1.0/gateway/connections/open"):
            return Response(
                200,
                content=json.dumps(
                    {
                        "endpoint": "wss://wss-open-connection.dingtalk.com/connect",
                        "ticket": f"ticket_{len(self.http_requests)}",
                    }
                ).encode(),
            )
        if (
            str(setup.url)
            == "https://oapi.dingtalk.com/robot/sendBySession?session=test"
        ):
            return Response(200, content=b'{"errcode":0,"errmsg":"ok"}')
        raise AssertionError(f"Unexpected HTTP request to {setup.url.host}")

    async def stream_request(
        self, setup: Request, *, chunk_size: int = 1024
    ) -> AsyncGenerator[Response, None]:
        yield Response(200, content=b"")

    def get_session(self, *args: Any, **kwargs: Any) -> HTTPClientSession:
        raise NotImplementedError

    @asynccontextmanager
    async def websocket(self, setup: Request) -> AsyncGenerator[WebSocket, None]:
        batch = self._ws_batches.pop(0) if self._ws_batches else []
        ws = _FakeWebSocket(setup, batch)
        self.opened_ws.append(ws)
        if len(self.opened_ws) >= 2:
            self.reconnected.set()
        yield ws


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def driver_factory(monkeypatch):
    def create(batches, *, config=None):
        driver = _FakeClientDriver(batches, config=config)
        monkeypatch.setattr(nonebot, "_driver", driver)
        return driver

    return create


@pytest.fixture
def callbacks():
    from pathlib import Path

    return json.loads(
        (Path(__file__).parent / "fixtures/callbacks.json").read_text(encoding="utf8")
    )


def json_response(status_code: int = 200, body: Any = None, headers=None) -> Response:
    return Response(
        status_code,
        content=json.dumps({} if body is None else body).encode(),
        headers=headers,
    )


@pytest.fixture
def api_factory(driver_factory, monkeypatch):
    """构造 Adapter/Bot，并把 `adapter.request` 换成按顺序出队的假响应。"""

    def create(responses):
        from nonebot.adapters.dingtalk import Adapter, Bot
        from nonebot.adapters.dingtalk.config import BotInfo

        driver = driver_factory([])
        adapter = Adapter(driver)
        bot = Bot(adapter, BotInfo(client_id="bot", client_secret="secret"))
        bot._token = "token"
        bot._token_expires = float("inf")
        queue = list(responses)
        calls: list[Request] = []

        async def request(setup: Request) -> Response:
            calls.append(setup)
            if not queue:
                raise AssertionError(f"Unexpected request to {setup.url}")
            item = queue.pop(0)
            return item() if callable(item) else item

        monkeypatch.setattr(adapter, "request", request)
        return adapter, bot, calls, queue

    return create
