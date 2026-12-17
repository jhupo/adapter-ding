"""Tests for events."""

import json

import pytest

from nonebot.adapters.dingtalk.event import (
    CardCallbackEvent,
    MessageEvent,
    parse_event,
)
from nonebot.adapters.dingtalk.internal.protocol import (
    SPEC_VERSION,
    FrameType,
    StreamTopic,
    decode_frame,
)


def _frame(
    frame_type: str,
    headers: dict[str, object],
    data: object,
    *,
    topic: str | None = None,
) -> object:
    return decode_frame(
        json.dumps(
            {
                "specVersion": SPEC_VERSION,
                "type": frame_type,
                "headers": {"topic": topic or "*", **headers},
                "data": data,
            }
        )
    )


def test_core_does_not_parse_subscriptions() -> None:
    assert parse_event(_frame(FrameType.EVENT, {"eventType": "robot_msg_read"}, "{}"), "bot") is None


def test_unknown_frame_types_and_topics_return_none() -> None:
    assert parse_event(_frame("SYSTEM", {"topic": StreamTopic.PING}, "{}"), "bot") is None
    assert (
        parse_event(
            _frame(FrameType.CALLBACK, {"messageId": "m"}, "{}", topic="/v1.0/unknown"),
            "bot",
        )
        is None
    )


def test_message_event_type_and_name() -> None:
    frame = _frame(
        FrameType.CALLBACK,
        {"messageId": "m1"},
        json.dumps(
            {
                "conversationType": "2",
                "msgId": "msg-1",
                "msgtype": "text",
                "text": {"content": "hi"},
            }
        ),
        topic=StreamTopic.BOT_MESSAGE,
    )
    event = parse_event(frame, "bot")
    assert isinstance(event, MessageEvent)
    assert event.get_type() == "message"
    assert event.get_event_name() == "message.group.text"


def test_card_callback_event_is_notice_and_tome() -> None:
    frame = _frame(
        FrameType.CALLBACK,
        {"messageId": "m1"},
        json.dumps({"outTrackId": "track", "userId": "u1"}),
        topic=StreamTopic.CARD_CALLBACK,
    )
    event = parse_event(frame, "bot")
    assert isinstance(event, CardCallbackEvent)
    assert event.get_type() == "notice"
    assert event.is_tome() is True
    assert event.get_user_id() == "u1"
    assert event.conversation.kind == "unknown"


@pytest.mark.parametrize(
    "content", ["{", "[]", {"cardPrivateData": {"params": "not json"}}, {"cardPrivateData": {"params": []}}]
)
def test_malformed_card_data_is_not_silently_replaced(content):
    from pydantic import ValidationError

    frame = _frame(FrameType.CALLBACK, {}, {"outTrackId": "track", "content": content}, topic=StreamTopic.CARD_CALLBACK)
    with pytest.raises(ValidationError):
        parse_event(frame, "bot")
