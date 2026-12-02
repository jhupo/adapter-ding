"""Tests for Stream wire protocol, ping/pong, 0s disconnect reconnect, and dedupe."""

import json
import sys

import anyio
import anyio.lowlevel
from nonebot.config import Config as NoneBotConfig
from nonebot.rule import TrieRule
import pytest

from nonebot import on_command
from nonebot.adapters.dingtalk import Adapter, Bot
from nonebot.adapters.dingtalk.config import BotInfo
from nonebot.adapters.dingtalk.event import (
    MessageEvent,
    PrivateMessageEvent,
    SubscriptionEvent,
    parse_event,
)
from nonebot.adapters.dingtalk.exception import StreamProtocolError
from nonebot.adapters.dingtalk.models.payload import StreamProtocol, StreamTopic


@pytest.mark.anyio
async def test_subscription_event_delivery(driver_factory, monkeypatch):
    def frame(message_id, data):
        return json.dumps(
            {
                "type": "EVENT",
                "headers": {
                    "topic": "*",
                    "eventType": "example_robot_event",
                    "eventId": "e1",
                    "messageId": message_id,
                    "eventCorpId": "corp",
                    "eventBornTime": "123",
                },
                "data": data,
            }
        )

    driver = driver_factory(
        [
            [
                frame("first", "invalid"),
                frame("second", '{"item":"x"}'),
                frame("retry", '{"item":"x"}'),
            ]
        ]
    )
    Adapter(driver)
    delivered = []
    received = anyio.Event()

    async def receive(bot, event):
        delivered.append(event)
        received.set()

    monkeypatch.setattr("nonebot.adapters.dingtalk.adapter.handle_event", receive)
    async with driver._lifespan:
        with anyio.fail_after(2):
            await received.wait()
            while len(driver.opened_ws[0].sent) < 3:
                await anyio.lowlevel.checkpoint()
    acks = [json.loads(value) for value in driver.opened_ws[0].sent]
    assert [
        (ack["code"], ack["headers"]["messageId"], json.loads(ack["data"])["status"])
        for ack in acks
    ] == [
        (500, "first", "LATER"),
        (200, "second", "SUCCESS"),
        (200, "retry", "SUCCESS"),
    ]
    (event,) = delivered
    assert isinstance(event, SubscriptionEvent)
    assert (
        event.get_event_name(),
        event.event_id,
        event.corp_id,
        event.born_time,
        event.data,
    ) == ("notice.example_robot_event", "e1", "corp", 123, {"item": "x"})


def test_stream_protocol() -> None:
    bot = BotInfo(
        client_id="ding_1",
        client_secret="sec_1",
    )
    protocol = StreamProtocol(bot)
    payload = protocol.handshake()
    assert payload["clientId"] == "ding_1"
    assert payload["subscriptions"] == [
        {"type": "CALLBACK", "topic": "/v1.0/im/bot/messages/get"},
        {"type": "CALLBACK", "topic": "/v1.0/card/instances/callback"},
        {"type": "EVENT", "topic": "*"},
    ]

    wss = protocol.connection_url(
        json.dumps({"endpoint": "wss://wss.dingtalk.com/connect", "ticket": "tk_99"})
    )
    assert str(wss) == "wss://wss.dingtalk.com/connect?ticket=tk_99"

    with pytest.raises(StreamProtocolError, match="Unsafe or invalid"):
        protocol.connection_url(
            json.dumps({"endpoint": "http://insecure.example.com/ws", "ticket": "tk"})
        )

    frame = protocol.decode(
        json.dumps(
            {
                "type": "CALLBACK",
                "headers": {
                    "topic": "/v1.0/im/bot/messages/get",
                    "messageId": "m_01",
                },
                "data": json.dumps({"msgtype": "text", "text": {"content": "hi"}}),
            }
        )
    )
    assert frame.message_id == "m_01"
    assert frame.data["msgtype"] == "text"
    event = parse_event(frame, bot.client_id)
    assert isinstance(event, MessageEvent)
    assert event.self_id == "ding_1"
    assert event.get_plaintext() == "hi"
    ack = json.loads(frame.ack())
    assert ack["code"] == 200
    assert ack["headers"]["messageId"] == "m_01"


@pytest.mark.anyio
async def test_failed_handshake_does_not_register_bot(driver_factory, monkeypatch):
    from nonebot.drivers import Response

    driver = driver_factory([])
    adapter = Adapter(driver)
    failed = anyio.Event()

    async def reject(request):
        failed.set()
        return Response(403, content=b"denied")

    monkeypatch.setattr(driver, "request", reject)
    async with driver._lifespan:
        with anyio.fail_after(2):
            await failed.wait()
        assert not driver.bots
        assert not adapter.bots
        assert not driver.opened_ws


@pytest.mark.anyio
async def test_invalid_frames_do_not_prevent_card_clicks(driver_factory, monkeypatch):
    def callback(message_id, data):
        return json.dumps(
            {
                "type": "CALLBACK",
                "headers": {
                    "topic": StreamTopic.CARD_CALLBACK,
                    "messageId": message_id,
                },
                "data": data,
            }
        )

    limit = sys.get_int_max_str_digits()
    invalid_json = '{"id":' + ("9" * (limit + 1) if limit else "?") + "}"
    ping = json.dumps(
        {"type": "SYSTEM", "headers": {"topic": "ping", "messageId": None}}
    )
    driver = driver_factory(
        [
            [
                invalid_json,
                callback("invalid-body", invalid_json),
                ping,
                callback(None, {"outTrackId": "card-1"}),
                callback(None, {"outTrackId": "card-2"}),
                callback("last-click", {"outTrackId": "card-3"}),
            ]
        ]
    )
    Adapter(driver)
    delivered = []
    received_last = anyio.Event()

    async def receive(bot, event):
        delivered.append(event.out_track_id)
        if event.out_track_id == "card-3":
            received_last.set()

    monkeypatch.setattr("nonebot.adapters.dingtalk.adapter.handle_event", receive)
    async with driver._lifespan:
        with anyio.fail_after(2):
            await received_last.wait()
    assert delivered == ["card-1", "card-2", "card-3"]
    acks = [json.loads(value) for value in driver.opened_ws[0].sent]
    assert [(ack["headers"]["messageId"], ack["code"]) for ack in acks] == [
        ("invalid-body", 500),
        ("last-click", 200),
    ]


@pytest.mark.anyio
async def test_stream_session_ping_dedupe_and_fast_disconnect_reconnect(
    driver_factory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    msg_frame = json.dumps(
        {
            "type": "CALLBACK",
            "headers": {
                "topic": "/v1.0/im/bot/messages/get",
                "messageId": "f_msg_1",
            },
            "data": json.dumps(
                {
                    "conversationType": "1",
                    "msgId": "dup_msg_id",
                    "sessionWebhook": "https://oapi.dingtalk.com/robot/sendBySession?session=test",
                    "msgtype": "text",
                    "senderStaffId": "staff_1",
                    "text": {"content": "/ping"},
                }
            ),
        }
    )
    dup_frame = json.dumps(
        {
            "type": "CALLBACK",
            "headers": {
                "topic": "/v1.0/im/bot/messages/get",
                "messageId": "f_msg_2",
            },
            "data": json.dumps(
                {
                    "conversationType": "1",
                    "msgId": "dup_msg_id",
                    "msgtype": "text",
                    "senderStaffId": "staff_1",
                    "text": {"content": "/ping"},
                }
            ),
        }
    )
    ping_frame = json.dumps(
        {
            "type": "SYSTEM",
            "headers": {"topic": "ping", "messageId": "f_ping"},
            "data": '{"opaque":"123"}',
        }
    )
    disconnect_frame = json.dumps(
        {
            "type": "SYSTEM",
            "headers": {"topic": "disconnect", "messageId": "f_disc"},
            "data": "{}",
        }
    )

    driver = driver_factory(
        [
            [ping_frame, msg_frame, dup_frame, disconnect_frame],
            [],
        ]
    )
    monkeypatch.setattr(driver, "_adapters", {})
    driver.register_adapter(Adapter)
    adapter = driver._adapters[Adapter.get_name()]

    handled: list[str] = []
    ping_done = anyio.Event()
    ping_cmd = on_command("ping")

    @ping_cmd.handle()
    async def _on_ping(bot: Bot, event: MessageEvent) -> None:
        assert event.self_id == "bot"
        assert isinstance(event, PrivateMessageEvent)
        assert not event.mentioned
        assert event.sender.id == "staff_1"
        assert await ping_cmd.send("pong") == {"errcode": 0, "errmsg": "ok"}
        replies = [
            r
            for r in driver.http_requests
            if str(r.url) == event.session_webhook.get_secret_value()
        ]
        assert len(replies) == 1
        assert replies[0].method == "POST"
        assert replies[0].json == {"msgtype": "text", "text": {"content": "pong"}}
        handled.append(event.msg_id)
        ping_done.set()

    try:
        async with driver._lifespan:
            with anyio.fail_after(2.0):
                await driver.reconnected.wait()
                await ping_done.wait()
            assert handled == ["dup_msg_id"]
            first_ws = driver.opened_ws[0]
            acks = [json.loads(s) for s in first_ws.sent]
            assert any(
                a["headers"]["messageId"] == "f_ping"
                and a["data"] == '{"opaque":"123"}'
                for a in acks
            )
            assert any(a["headers"]["messageId"] == "f_msg_1" for a in acks)
            assert any(a["headers"]["messageId"] == "f_msg_2" for a in acks)
    finally:
        ping_cmd.destroy()
        TrieRule.prefix.pop("/ping", None)

    assert adapter.bots == {}


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("second_bot", "error"),
    [
        ({"DINGTALK_CLIENT_ID": "b"}, "DINGTALK_SECRET"),
        ({"DINGTALK_CLIENT_ID": "a", "DINGTALK_SECRET": "two"}, "Duplicate"),
    ],
)
async def test_startup_validates_all_bots_before_connecting(
    driver_factory, monkeypatch, second_bot, error
):
    bots = [{"DINGTALK_CLIENT_ID": "a", "DINGTALK_SECRET": "one"}, second_bot]
    driver = driver_factory([], config=NoneBotConfig(dingtalk_bots=bots))
    with pytest.raises(ValueError, match=error):
        Adapter(driver)
    assert not driver.http_requests


@pytest.mark.anyio
async def test_two_bots_receive_the_same_message_id_independently(
    driver_factory, monkeypatch
):
    bots = [
        {"DINGTALK_CLIENT_ID": "a", "DINGTALK_SECRET": "test-a"},
        {"DINGTALK_CLIENT_ID": "b", "DINGTALK_SECRET": "test-b"},
    ]
    raw = json.dumps(
        {
            "type": "CALLBACK",
            "headers": {"topic": "/v1.0/im/bot/messages/get", "messageId": "same"},
            "data": {"msgtype": "text", "text": {"content": "hello"}},
        }
    )
    driver = driver_factory([[raw], [raw]], config=NoneBotConfig(dingtalk_bots=bots))
    adapter = Adapter(driver)
    seen = []
    done = anyio.Event()

    async def receive(bot, event):
        if isinstance(event, MessageEvent):
            seen.append((bot.self_id, event.self_id))
            if len(seen) == 2:
                done.set()

    monkeypatch.setattr("nonebot.adapters.dingtalk.adapter.handle_event", receive)
    async with driver._lifespan:
        with anyio.fail_after(2):
            await done.wait()
    assert sorted(seen) == [("a", "a"), ("b", "b")]
    assert {
        (req.json["clientId"], req.json["clientSecret"]) for req in driver.http_requests
    } == {("a", "test-a"), ("b", "test-b")}
    assert not adapter.bots


@pytest.mark.anyio
async def test_adapter_receives_after_driver_restart(
    driver_factory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    raw = json.dumps(
        {
            "type": "CALLBACK",
            "headers": {"topic": "/v1.0/im/bot/messages/get", "messageId": "m"},
            "data": {
                "conversationType": "1",
                "msgtype": "text",
                "text": {"content": "hi"},
            },
        }
    )
    driver = driver_factory([[raw], [raw]])
    adapter = Adapter(driver)
    received_bots = []

    async def receive(bot, event):
        if isinstance(event, MessageEvent):
            received_bots.append(bot)
            received.set()

    monkeypatch.setattr("nonebot.adapters.dingtalk.adapter.handle_event", receive)
    for _ in range(2):
        received = anyio.Event()
        async with driver._lifespan:
            with anyio.fail_after(2):
                await received.wait()
        assert adapter.bots == {}
    assert [bot.self_id for bot in received_bots] == ["bot"] * 2
    assert received_bots[0] is not received_bots[1]


@pytest.mark.anyio
async def test_card_callback_has_no_session_reply(
    driver_factory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from nonebot.exception import ApiNotAvailable

    from nonebot.adapters.dingtalk import Message
    from nonebot.adapters.dingtalk.event import CardCallbackEvent

    received = anyio.Event()
    delivered = []

    async def receive(bot, event):
        if isinstance(event, CardCallbackEvent):
            delivered.append((bot, event))
            received.set()

    raw = json.dumps(
        {
            "type": "CALLBACK",
            "headers": {
                "topic": "/v1.0/card/instances/callback",
                "messageId": "click",
            },
            "data": {
                "outTrackId": "card",
                "userId": "actor",
                "content": json.dumps(
                    {
                        "eventId": "first-click",
                        "a2uiEvent": {
                            "action": {
                                "name": "submit_incident",
                                "context": {"form": {"number": 3}},
                            }
                        },
                    }
                ),
            },
        }
    )
    invalid = json.loads(raw)
    invalid["data"]["userId"] = {}
    retry = raw.replace('"messageId": "click"', '"messageId": "retry"')
    another_click = retry.replace("first-click", "second-click")
    driver = driver_factory(
        [["bad frame", json.dumps(invalid), raw, retry, another_click]]
    )
    adapter = Adapter(driver)
    monkeypatch.setattr("nonebot.adapters.dingtalk.adapter.handle_event", receive)
    async with driver._lifespan:
        with anyio.fail_after(2):
            await received.wait()
            while len(driver.opened_ws[0].sent) < 4 or len(delivered) < 2:
                await anyio.lowlevel.checkpoint()
    acks = [json.loads(raw_ack) for raw_ack in driver.opened_ws[0].sent]
    assert [event.event_id for _, event in delivered] == ["first-click", "second-click"]
    bot, event = delivered[0]
    assert bot.adapter is adapter
    assert isinstance(event, CardCallbackEvent)
    assert (
        event.out_track_id,
        event.action_name,
        event.context,
        event.sender.id,
    ) == ("card", "submit_incident", {"form": {"number": 3}}, "actor")
    assert all(json.loads(a["data"]) == {} for a in acks)
    assert [a["code"] for a in acks] == [500, 200, 200, 200]
    message = Message("done")
    with pytest.raises(ValueError, match="no session webhook"):
        await bot.send(event, message)
    with pytest.raises(ApiNotAvailable):
        await bot.call_api("unknown_api")


@pytest.mark.anyio
async def test_waiting_matcher_allows_next_message_and_ping(driver_factory, callbacks):
    def frame(msg_id):
        return json.dumps(
            {
                "type": "CALLBACK",
                "headers": {"topic": StreamTopic.BOT_MESSAGE, "messageId": msg_id},
                "data": {
                    "msgId": msg_id,
                    "conversationType": "1",
                    "senderId": "u",
                    "msgtype": "text",
                    "text": {"content": "/batch"},
                },
            }
        )

    driver = driver_factory(
        [[frame("first"), frame("second"), json.dumps(callbacks["ping"])]]
    )
    Adapter(driver)
    matcher = on_command("batch")
    first = anyio.Event()
    second = anyio.Event()
    release = anyio.Event()

    @matcher.handle()
    async def batch(event: MessageEvent):
        if event.msg_id == "first":
            first.set()
            await release.wait()
        else:
            await first.wait()
            second.set()

    try:
        async with driver._lifespan:
            try:
                with anyio.fail_after(3):
                    await second.wait()
                    while not any(
                        json.loads(ack)["headers"]["messageId"] == "heartbeat"
                        for ack in driver.opened_ws[0].sent
                    ):
                        await anyio.lowlevel.checkpoint()
            finally:
                release.set()
    finally:
        matcher.destroy()
        TrieRule.prefix.pop("/batch", None)
