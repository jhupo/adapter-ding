"""Tests for events."""

import json

import pytest

from nonebot.adapters.dingtalk.event import (
    CardCallbackEvent,
    MessageEvent,
    NoticeEvent,
    SubscriptionEvent,
    parse_event,
)
from nonebot.adapters.dingtalk.events import (
    SUBSCRIPTION_EVENTS,
    ChatAddMemberEvent,
    ChatUpdateTitleEvent,
    RobotMessageReadEvent,
    UserLeaveOrgEvent,
    WorkflowTaskChangeBroadcastEvent,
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


def _event_frame(event_type: str | None, data: object = "{}", **extra: object):
    headers: dict[str, object] = {
        "messageId": "m1",
        "eventId": "ev-1",
        "eventCorpId": "corp-1",
        "eventBornTime": "1700000000000",
    }
    if event_type is not None:
        headers["eventType"] = event_type
    headers.update(extra)
    return _frame(FrameType.EVENT, headers, data)


def test_registry_covers_every_declared_event() -> None:
    assert len(SUBSCRIPTION_EVENTS) == 20
    for name, cls in SUBSCRIPTION_EVENTS.items():
        assert cls.EVENT_NAME == name
        assert issubclass(cls, SubscriptionEvent)


@pytest.mark.parametrize(("event_type", "cls"), sorted(SUBSCRIPTION_EVENTS.items()))
def test_registered_event_types_route_to_typed_classes(event_type, cls) -> None:
    event = parse_event(_event_frame(event_type), "bot")
    assert isinstance(event, cls)
    assert event.event_type == event_type
    assert event.event_id == "ev-1"
    assert event.corp_id == "corp-1"
    assert event.born_time == 1700000000000
    assert event.get_type() == "notice"
    assert event.get_event_name() == f"notice.{event_type}"
    assert isinstance(event, NoticeEvent)


def test_unregistered_and_missing_event_type_fall_back() -> None:
    unknown = parse_event(_event_frame("not_registered"), "bot")
    assert type(unknown) is SubscriptionEvent
    assert unknown.get_event_name() == "notice.not_registered"

    missing = parse_event(_event_frame(None), "bot")
    assert type(missing) is SubscriptionEvent
    assert missing.event_type == ""
    assert missing.get_event_name() == "notice."


def test_typed_fields_are_filled_from_data_aliases() -> None:
    event = parse_event(
        _event_frame(
            "chat_add_member",
            json.dumps(
                {
                    "timeStamp": 1700000000000,
                    "chatId": "chat-1",
                    "openConversationId": "conv-1",
                    "userId": ["u1", "u2"],
                    "unionId": ["un1"],
                    "operator": "op",
                    "operatorUnionId": "op-un",
                }
            ),
        ),
        "bot",
    )
    assert isinstance(event, ChatAddMemberEvent)
    assert event.user_ids == ["u1", "u2"]
    assert event.union_ids == ["un1"]
    assert event.open_conversation_id == "conv-1"
    assert event.operator_union_id == "op-un"
    assert event.time_stamp == 1700000000000

    title = parse_event(
        _event_frame("chat_update_title", json.dumps({"title": "新群名"})),
        "bot",
    )
    assert isinstance(title, ChatUpdateTitleEvent)
    assert title.title == "新群名"

    read = parse_event(
        _event_frame(
            "robot_msg_read",
            json.dumps({"processQueryKey": "qk", "operatTime": "1700000000000"}),
        ),
        "bot",
    )
    assert isinstance(read, RobotMessageReadEvent)
    assert read.process_query_key == "qk"

    leave = parse_event(
        _event_frame("user_leave_org", json.dumps({"unionid": "un-1", "dingId": "d1"})),
        "bot",
    )
    assert isinstance(leave, UserLeaveOrgEvent)
    assert leave.union_id == "un-1"
    assert leave.ding_id == "d1"

    task = parse_event(
        _event_frame(
            "workflow_task_change_broadcast",
            json.dumps({"type": "start", "taskId": "t1", "finshTime": 1}),
        ),
        "bot",
    )
    assert isinstance(task, WorkflowTaskChangeBroadcastEvent)
    assert task.change_type == "start"
    assert task.task_id == "t1"
    assert task.finish_time == 1


def test_headers_fields_win_over_data_keys() -> None:
    event = parse_event(
        _event_frame(
            "chat_add_member",
            json.dumps({"corpId": "data-corp", "eventId": "data-id", "userId": ["u1"]}),
        ),
        "bot",
    )
    assert isinstance(event, ChatAddMemberEvent)
    assert event.corp_id == "corp-1"
    assert event.event_id == "ev-1"
    assert event.data["corpId"] == "data-corp"


def test_get_type_is_cheap_for_every_event_class() -> None:
    for cls in SUBSCRIPTION_EVENTS.values():
        event = parse_event(_event_frame(cls.EVENT_NAME), "bot")
        assert event.get_type() == "notice"
        with pytest.raises(ValueError, match="no sender ID"):
            event.get_user_id()
        with pytest.raises(ValueError, match="no message"):
            event.get_message()
        assert event.is_tome() is False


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
