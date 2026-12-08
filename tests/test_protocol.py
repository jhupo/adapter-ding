"""协议层单测：握手、连接地址、解码、ACK 语义与去重键。"""

import json

import pytest

from nonebot.adapters.dingtalk.exception import StreamProtocolError
from nonebot.adapters.dingtalk.internal.protocol import (
    OPEN_CONNECTION_PATH,
    SPEC_VERSION,
    FrameType,
    StreamTopic,
    connection_url,
    decode,
    handshake,
)


def _frame(**overrides: object) -> str:
    payload: dict[str, object] = {
        "specVersion": SPEC_VERSION,
        "type": FrameType.CALLBACK,
        "headers": {
            "topic": StreamTopic.BOT_MESSAGE,
            "contentType": "application/json",
            "messageId": "m1",
            "time": 1700000000000,
            "appId": "app",
            "connectionId": "conn",
        },
        "data": json.dumps({"msgId": "msg-1"}),
    }
    payload.update(overrides)
    return json.dumps(payload)


def test_handshake_contains_ua_subscriptions_and_optional_local_ip() -> None:
    subscriptions = [{"type": "CALLBACK", "topic": StreamTopic.BOT_MESSAGE}]
    body = handshake("cid", "sec", subscriptions, local_ip="10.0.0.1")
    assert body["clientId"] == "cid"
    assert body["clientSecret"] == "sec"
    assert body["subscriptions"] == subscriptions
    assert body["localIp"] == "10.0.0.1"
    assert body["ua"].startswith("nonebot-adapter-dingtalk/")
    assert "localIp" not in handshake("cid", "sec", subscriptions)


def test_connection_url_appends_ticket_and_rejects_unsafe_endpoints() -> None:
    url = connection_url(
        json.dumps({"endpoint": "wss://wss.dingtalk.com/connect", "ticket": "tk_99"})
    )
    assert url == "wss://wss.dingtalk.com/connect?ticket=tk_99"
    assert OPEN_CONNECTION_PATH == "/v1.0/gateway/connections/open"

    for endpoint in (
        "http://insecure.example.com/ws",
        "wss://user:pass@wss.dingtalk.com/connect",
    ):
        with pytest.raises(StreamProtocolError, match="Unsafe or invalid"):
            connection_url(json.dumps({"endpoint": endpoint, "ticket": "tk"}))

    with pytest.raises(StreamProtocolError, match="missing endpoint or ticket"):
        connection_url(json.dumps({"endpoint": "wss://wss.dingtalk.com/connect"}))


def test_decode_requires_supported_spec_version() -> None:
    frame = decode(_frame())
    assert frame.spec_version == SPEC_VERSION
    assert frame.type == FrameType.CALLBACK
    assert frame.topic == StreamTopic.BOT_MESSAGE
    assert frame.message_id == "m1"
    assert frame.headers.app_id == "app"
    assert frame.headers.connection_id == "conn"
    assert frame.data == {"msgId": "msg-1"}

    with pytest.raises(StreamProtocolError, match="specVersion"):
        decode(json.dumps({"type": "CALLBACK", "headers": {}, "data": "{}"}))
    with pytest.raises(StreamProtocolError, match="specVersion"):
        decode(_frame(specVersion="2.0"))
    with pytest.raises(StreamProtocolError, match="headers must be a JSON object"):
        decode(_frame(headers="nope"))
    with pytest.raises(StreamProtocolError, match="Invalid Stream JSON frame"):
        decode("{")
    with pytest.raises(StreamProtocolError, match="root must be a JSON object"):
        decode("[]")


def test_decode_keeps_raw_data_and_tolerates_unparsable_data() -> None:
    frame = decode(_frame(data='{"opaque":1}'))
    assert frame.data == {"opaque": 1}
    assert frame.raw_data == '{"opaque":1}'

    raw = decode(_frame(data="not json"))
    assert raw.data is None
    assert raw.raw_data == "not json"

    object_data = decode(_frame(data={"msgId": "msg-2"}))
    assert object_data.data == {"msgId": "msg-2"}


def test_ack_semantics_per_frame_type() -> None:
    ping = decode(
        _frame(
            type=FrameType.SYSTEM,
            headers={"topic": StreamTopic.PING, "messageId": "p1"},
            data='{"opaque":"123"}',
        )
    )
    ack = json.loads(ping.ack())
    assert ack["code"] == 200
    assert ack["headers"]["messageId"] == "p1"
    assert ack["headers"]["contentType"] == "application/json"
    assert ack["data"] == '{"opaque":"123"}'

    callback_ack = json.loads(decode(_frame()).ack())
    assert callback_ack["data"] == "{}"

    event = decode(
        _frame(
            type=FrameType.EVENT,
            headers={
                "topic": "*",
                "messageId": "e1",
                "eventId": "ev-1",
                "eventType": "chat_add_member",
            },
            data="{}",
        )
    )
    assert json.loads(event.ack())["data"] == '{"status": "SUCCESS"}'
    not_found = json.loads(event.ack(code=404))
    assert not_found["code"] == 404
    assert not_found["message"] == "Not Found"


def test_dedupe_keys_follow_frame_kind() -> None:
    assert decode(_frame()).dedupe_key == f"{StreamTopic.BOT_MESSAGE}:msg-1"

    card = decode(
        _frame(
            headers={
                "topic": StreamTopic.CARD_CALLBACK,
                "messageId": "c1",
            },
            data=json.dumps({"outTrackId": "track"}),
        )
    )
    assert card.dedupe_key == f"{StreamTopic.CARD_CALLBACK}:c1:track"

    event = decode(
        _frame(
            type=FrameType.EVENT,
            headers={"topic": "*", "messageId": "e1", "eventId": "ev-1"},
            data="{}",
        )
    )
    assert event.dedupe_key == "EVENT:ev-1"

    without_ids = decode(_frame(headers={"topic": StreamTopic.BOT_MESSAGE}, data="{}"))
    assert without_ids.dedupe_key is None
