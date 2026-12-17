"""Tests for protocol."""

import json

import pytest

from nonebot.adapters.dingtalk.exception import DingTalkProtocolError
from nonebot.adapters.dingtalk.internal.protocol import (
    OPEN_CONNECTION_PATH,
    SPEC_VERSION,
    FrameType,
    StreamTopic,
    build_handshake_payload,
    decode_frame,
    parse_connection_url,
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
    body = build_handshake_payload("cid", "sec", subscriptions, local_ip="10.0.0.1")
    assert body["clientId"] == "cid"
    assert body["clientSecret"] == "sec"
    assert body["subscriptions"] == subscriptions
    assert body["localIp"] == "10.0.0.1"
    assert body["ua"].startswith("nonebot-adapter-dingtalk/")
    assert "localIp" not in build_handshake_payload("cid", "sec", subscriptions)


def test_connection_url_appends_ticket_and_rejects_unsafe_endpoints() -> None:
    url = parse_connection_url(json.dumps({"endpoint": "wss://wss.dingtalk.com/connect", "ticket": "tk_99"}))
    assert url == "wss://wss.dingtalk.com/connect?ticket=tk_99"
    assert OPEN_CONNECTION_PATH == "/v1.0/gateway/connections/open"

    for endpoint in (
        "http://insecure.example.com/ws",
        "wss://user:pass@wss.dingtalk.com/connect",
    ):
        with pytest.raises(DingTalkProtocolError, match="Unsafe or invalid"):
            parse_connection_url(json.dumps({"endpoint": endpoint, "ticket": "tk"}))

    with pytest.raises(DingTalkProtocolError, match="missing endpoint or ticket"):
        parse_connection_url(json.dumps({"endpoint": "wss://wss.dingtalk.com/connect"}))


def test_decode_requires_supported_spec_version() -> None:
    frame = decode_frame(_frame())
    assert frame.spec_version == SPEC_VERSION
    assert frame.type == FrameType.CALLBACK
    assert frame.topic == StreamTopic.BOT_MESSAGE
    assert frame.message_id == "m1"
    assert frame.headers.app_id == "app"
    assert frame.headers.connection_id == "conn"
    assert frame.data == {"msgId": "msg-1"}

    with pytest.raises(DingTalkProtocolError, match="specVersion"):
        decode_frame(json.dumps({"type": "CALLBACK", "headers": {}, "data": "{}"}))
    with pytest.raises(DingTalkProtocolError, match="specVersion"):
        decode_frame(_frame(specVersion="2.0"))
    with pytest.raises(DingTalkProtocolError, match="headers must be a JSON object"):
        decode_frame(_frame(headers="nope"))
    with pytest.raises(DingTalkProtocolError, match="Invalid Stream JSON frame"):
        decode_frame("{")
    with pytest.raises(DingTalkProtocolError, match="root must be a JSON object"):
        decode_frame("[]")


def test_decode_keeps_raw_data_and_tolerates_unparsable_data() -> None:
    frame = decode_frame(_frame(data='{"opaque":1}'))
    assert frame.data == {"opaque": 1}
    assert frame.raw_data == '{"opaque":1}'

    raw = decode_frame(_frame(data="not json"))
    assert raw.data is None
    assert raw.raw_data == "not json"

    object_data = decode_frame(_frame(data={"msgId": "msg-2"}))
    assert object_data.data == {"msgId": "msg-2"}


def test_ack_semantics_per_frame_type() -> None:
    ping = decode_frame(
        _frame(
            type=FrameType.SYSTEM,
            headers={"topic": StreamTopic.PING, "messageId": "p1"},
            data='{"opaque":"123"}',
        )
    )
    ack = json.loads(ping.build_ack())
    assert ack["code"] == 200
    assert ack["headers"]["messageId"] == "p1"
    assert ack["headers"]["contentType"] == "application/json"
    assert ack["data"] == '{"opaque":"123"}'

    callback_ack = json.loads(decode_frame(_frame()).build_ack())
    assert callback_ack["data"] == "{}"

    event = decode_frame(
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
    assert json.loads(event.build_ack())["data"] == '{"status": "SUCCESS"}'
    not_found = json.loads(event.build_ack(code=404))
    assert not_found["code"] == 404
    assert not_found["message"] == "Not Found"


def test_dedupe_keys_follow_frame_kind() -> None:
    assert decode_frame(_frame()).dedupe_key == f"{StreamTopic.BOT_MESSAGE}:msg-1"

    card = decode_frame(
        _frame(
            headers={
                "topic": StreamTopic.CARD_CALLBACK,
                "messageId": "c1",
            },
            data=json.dumps({"outTrackId": "track"}),
        )
    )
    assert card.dedupe_key == f"{StreamTopic.CARD_CALLBACK}:c1:track"

    event = decode_frame(
        _frame(
            type=FrameType.EVENT,
            headers={"topic": "*", "messageId": "e1", "eventId": "ev-1"},
            data="{}",
        )
    )
    assert event.dedupe_key == "EVENT:ev-1"

    without_ids = decode_frame(_frame(headers={"topic": StreamTopic.BOT_MESSAGE}, data="{}"))
    assert without_ids.dedupe_key is None
