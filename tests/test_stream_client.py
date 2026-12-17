"""Tests for stream client."""

import json

import anyio
import anyio.lowlevel
from nonebot.config import Config as NoneBotConfig
import pytest

from nonebot.adapters.dingtalk import Adapter
from nonebot.adapters.dingtalk.event import (
    CardCallbackEvent,
    MessageEvent,
    PrivateMessageEvent,
)
from nonebot.adapters.dingtalk.internal.protocol import (
    SPEC_VERSION,
    FrameType,
    StreamTopic,
    decode_frame,
)


def callback_frame(message_id: str, data: object, *, topic: str = StreamTopic.BOT_MESSAGE) -> str:
    return json.dumps(
        {
            "specVersion": SPEC_VERSION,
            "type": FrameType.CALLBACK,
            "headers": {"topic": topic, "messageId": message_id},
            "data": data,
        }
    )


def event_frame(message_id: str, event_type: str, data: object = "{}") -> str:
    return json.dumps(
        {
            "specVersion": SPEC_VERSION,
            "type": FrameType.EVENT,
            "headers": {
                "topic": "*",
                "messageId": message_id,
                "eventId": f"ev-{message_id}",
                "eventType": event_type,
                "eventCorpId": "corp",
                "eventBornTime": "123",
            },
            "data": data,
        }
    )


def text_message(msg_id: str, content: str = "/ping") -> dict[str, object]:
    return {
        "conversationType": "1",
        "msgId": msg_id,
        "sessionWebhook": "https://oapi.dingtalk.com/robot/sendBySession?session=test",
        "msgtype": "text",
        "senderStaffId": "staff_1",
        "text": {"content": content},
    }


def _acks(driver) -> list[dict]:
    if not driver.opened_ws:
        return []
    return [json.loads(raw) for raw in driver.opened_ws[0].sent]


@pytest.mark.anyio
async def test_ping_echo_and_disconnect_reconnects_immediately(driver_factory, monkeypatch) -> None:
    ping = json.dumps(
        {
            "specVersion": SPEC_VERSION,
            "type": FrameType.SYSTEM,
            "headers": {"topic": StreamTopic.PING, "messageId": "f_ping"},
            "data": '{"opaque":"123"}',
        }
    )
    disconnect = json.dumps(
        {
            "specVersion": SPEC_VERSION,
            "type": FrameType.SYSTEM,
            "headers": {"topic": StreamTopic.DISCONNECT, "messageId": "f_disc"},
            "data": "{}",
        }
    )
    driver = driver_factory([[ping, disconnect], []])
    Adapter(driver)
    async with driver._lifespan:
        with anyio.fail_after(2):
            await driver.reconnected.wait()

    # Echo ping data but do not acknowledge disconnects.
    assert [(ack["headers"]["messageId"], ack["data"]) for ack in _acks(driver)] == [("f_ping", '{"opaque":"123"}')]
    handshakes = [request for request in driver.http_requests if request.url.path == "/v1.0/gateway/connections/open"]
    assert len(handshakes) >= 2
    body = handshakes[0].json
    assert body["subscriptions"] == [
        {"type": "CALLBACK", "topic": StreamTopic.BOT_MESSAGE},
        {"type": "CALLBACK", "topic": StreamTopic.CARD_CALLBACK},
    ]
    assert body["ua"].startswith("nonebot-adapter-dingtalk/")


@pytest.mark.anyio
async def test_unknown_topic_is_acked_with_404(driver_factory, monkeypatch) -> None:
    driver = driver_factory([[callback_frame("u1", "{}", topic="/v1.0/unknown")]])
    Adapter(driver)
    delivered: list[object] = []

    async def receive(bot, event):
        delivered.append(event)

    monkeypatch.setattr("nonebot.adapters.dingtalk.adapter.handle_event", receive)
    async with driver._lifespan:
        with anyio.fail_after(2):
            while not _acks(driver):
                await anyio.lowlevel.checkpoint()
    assert [(ack["code"], ack["headers"]["messageId"]) for ack in _acks(driver)] == [(404, "u1")]
    assert delivered == []


@pytest.mark.anyio
async def test_frames_are_acked_before_parsing_and_deduped(driver_factory, monkeypatch) -> None:
    driver = driver_factory(
        [
            [
                "not json",
                json.dumps({"specVersion": "9.9", "type": "CALLBACK", "headers": {}}),
                callback_frame("bad-data", '{"msgId":"x","atUsers":"nope"}'),
                callback_frame("first", text_message("dup_msg_id")),
                callback_frame("second", text_message("dup_msg_id")),
            ]
        ]
    )
    Adapter(driver)
    delivered: list[MessageEvent] = []
    done = anyio.Event()

    async def receive(bot, event):
        delivered.append(event)
        done.set()

    monkeypatch.setattr("nonebot.adapters.dingtalk.adapter.handle_event", receive)
    async with driver._lifespan:
        with anyio.fail_after(2):
            await done.wait()
            while len(_acks(driver)) < 3:
                await anyio.lowlevel.checkpoint()

    # Invalid envelopes get no ACK; invalid payloads are acknowledged before parsing.
    assert [ack["headers"]["messageId"] for ack in _acks(driver)] == [
        "bad-data",
        "first",
        "second",
    ]
    assert [ack["code"] for ack in _acks(driver)] == [200, 200, 200]
    assert [event.msg_id for event in delivered] == ["dup_msg_id"]
    assert isinstance(delivered[0], PrivateMessageEvent)


@pytest.mark.anyio
async def test_card_callback_acks_empty_object(driver_factory, monkeypatch) -> None:
    raw = callback_frame(
        "click",
        {
            "outTrackId": "track",
            "userId": "actor",
            "openSpaceId": "dtv1.card//IM_GROUP.team",
            "content": json.dumps({"cardPrivateData": {"actionIds": ["go"], "params": {"n": 2}}}),
        },
        topic=StreamTopic.CARD_CALLBACK,
    )
    driver = driver_factory([[raw, raw]])
    Adapter(driver)
    delivered: list[CardCallbackEvent] = []
    done = anyio.Event()

    async def receive(bot, event):
        delivered.append(event)
        done.set()

    monkeypatch.setattr("nonebot.adapters.dingtalk.adapter.handle_event", receive)
    async with driver._lifespan:
        with anyio.fail_after(2):
            await done.wait()
            while len(_acks(driver)) < 2:
                await anyio.lowlevel.checkpoint()

    assert [json.loads(ack["data"]) for ack in _acks(driver)] == [{}, {}]
    assert len(delivered) == 1
    event = delivered[0]
    assert event.out_track_id == "track"
    assert event.action_ids == ["go"]
    assert event.params == {"n": 2}
    assert event.sender.id == "actor"
    assert event.conversation.kind == "group"
    assert event.conversation.id == "team"
    assert event.get_event_name() == "notice.card_callback"


def test_language_resources_and_disabled_subscriptions(driver_factory):
    from string import Formatter

    default = Adapter(driver_factory([], config=NoneBotConfig(dingtalk_event_subscriptions=["custom"])))
    assert default.subscription_parser is None
    assert default.messages["plugin_name"] == "钉钉事件订阅"
    english = Adapter(driver_factory([], config=NoneBotConfig(dingtalk_language="en-US")))
    assert default.messages.keys() == english.messages.keys()
    for key, text in default.messages.items():
        assert {field for _, field, _, _ in Formatter().parse(text) if field is not None} == {
            field for _, field, _, _ in Formatter().parse(english.messages[key]) if field is not None
        }


@pytest.mark.anyio
async def test_builtin_event_plugin(driver_factory, monkeypatch) -> None:
    import nonebot

    frames = [
        event_frame("m1", "robot_msg_read", {"processQueryKey": "k", "self_id": "bad", "event_id": "bad"}),
        event_frame("m1", "robot_msg_read"),
        event_frame("m2", "robot_msg_recall"),
        event_frame("m3", "chat_add_member"),
    ]
    driver = driver_factory(
        [frames],
        config=NoneBotConfig(
            dingtalk_bots=[{"DINGTALK_CLIENT_ID": "bot", "DINGTALK_SECRET": "s"}],
            dingtalk_language="en-US",
        ),
    )
    monkeypatch.setattr(driver, "_adapters", {})
    driver.register_adapter(Adapter)
    plugin = nonebot.load_plugin("nonebot.adapters.dingtalk.builtins.dingtalk_events")
    assert plugin is not None
    assert plugin.metadata.name == "DingTalk events"
    events = plugin.module
    with pytest.raises(ValueError, match="pattern"):
        events.Config(dingtalk_event_subscriptions=["*"])
    delivered = []

    async def receive(bot, event):
        delivered.append(event)

    monkeypatch.setattr("nonebot.adapters.dingtalk.adapter.handle_event", receive)
    async with driver._lifespan:
        with anyio.fail_after(2):
            while len(_acks(driver)) < 4 or len(delivered) < 2:
                await anyio.lowlevel.checkpoint()
    assert driver.http_requests[0].json["subscriptions"][-1] == {"type": "EVENT", "topic": "*"}
    assert [ack["code"] for ack in _acks(driver)] == [200] * 4
    assert [type(event) for event in delivered] == [events.RobotMessageReadEvent, events.RobotMessageRecallEvent]
    read = delivered[0]
    assert (read.process_query_key, read.self_id, read.event_id) == ("k", "bot", "ev-m1")
    assert read.data["event_id"] == "bad"
    assert read.get_event_name() == "notice.robot_msg_read"

    monkeypatch.setattr(
        events, "_subscriptions", events.Config(dingtalk_event_subscriptions=["custom"]).dingtalk_event_subscriptions
    )
    custom = events.parse_subscription(decode_frame(event_frame("x", "custom", {"a": 1})), "bot")
    assert type(custom) is events.SubscriptionEvent
    assert custom.data == {"a": 1}
    assert not custom.model_extra
    assert events.parse_subscription(decode_frame(event_frame("y", "robot_msg_read")), "bot") is None


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("second_bot", "error"),
    [
        ({"DINGTALK_CLIENT_ID": "b"}, "DINGTALK_SECRET"),
        ({"DINGTALK_CLIENT_ID": "a", "DINGTALK_SECRET": "two"}, "Duplicate"),
    ],
)
async def test_startup_validates_all_bots_before_connecting(driver_factory, second_bot, error) -> None:
    bots = [{"DINGTALK_CLIENT_ID": "a", "DINGTALK_SECRET": "one"}, second_bot]
    driver = driver_factory([], config=NoneBotConfig(dingtalk_bots=bots))
    with pytest.raises(ValueError, match=error):
        Adapter(driver)
    assert not driver.http_requests


@pytest.mark.anyio
async def test_two_bots_receive_the_same_message_id_independently(driver_factory, monkeypatch) -> None:
    bots = [
        {"DINGTALK_CLIENT_ID": "a", "DINGTALK_SECRET": "test-a"},
        {"DINGTALK_CLIENT_ID": "b", "DINGTALK_SECRET": "test-b"},
    ]
    raw = callback_frame("same", text_message("msg"))
    driver = driver_factory([[raw], [raw]], config=NoneBotConfig(dingtalk_bots=bots))
    Adapter(driver)
    seen: list[tuple[str, str]] = []
    done = anyio.Event()

    async def receive(bot, event):
        seen.append((bot.self_id, event.self_id))
        if len(seen) == 2:
            done.set()

    monkeypatch.setattr("nonebot.adapters.dingtalk.adapter.handle_event", receive)
    async with driver._lifespan:
        with anyio.fail_after(2):
            await done.wait()
    assert sorted(seen) == [("a", "a"), ("b", "b")]
    assert {(req.json["clientId"], req.json["clientSecret"]) for req in driver.http_requests} == {
        ("a", "test-a"),
        ("b", "test-b"),
    }


@pytest.mark.anyio
async def test_adapter_receives_after_driver_restart(driver_factory, monkeypatch) -> None:
    raw = callback_frame("m", text_message("msg", "hi"))
    driver = driver_factory([[raw], [raw]])
    adapter = Adapter(driver)
    received_bots: list[object] = []

    async def receive(bot, event):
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
async def test_unexpected_decoder_failure_is_not_a_bad_frame(driver_factory, monkeypatch):
    from unittest.mock import AsyncMock

    from nonebot.adapters.dingtalk.internal import stream

    driver = driver_factory([])
    client = stream.StreamClient(
        http=driver,
        websocket=driver,
        client_id="id",
        client_secret="secret",
        subscriptions=[],
        messages=Adapter(driver).messages,
        on_frame=AsyncMock(),
        local_ip="127.0.0.1",
    )
    ws = AsyncMock()
    ws.receive.side_effect = ["{", "ok"]
    original = stream.decode_frame

    def decode(raw):
        if raw == "ok":
            raise RuntimeError("decoder bug")
        return original(raw)

    monkeypatch.setattr(stream, "decode_frame", decode)
    with pytest.raises(RuntimeError, match="decoder bug"):
        await client._receive_loop(ws)
    assert ws.receive.await_count == 2
