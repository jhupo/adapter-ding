"""Tests for message segments."""

import json
import time

from conftest import json_response
import pytest

from nonebot.adapters.dingtalk.event import MessageEvent, parse_event
from nonebot.adapters.dingtalk.internal.protocol import (
    SPEC_VERSION,
    FrameType,
    StreamTopic,
    decode_frame,
)
from nonebot.adapters.dingtalk.message import (
    ActionCard,
    At,
    Audio,
    Empty,
    FeedCard,
    File,
    Image,
    Link,
    Markdown,
    Message,
    TemplateCard,
    Text,
    Unknown,
    Video,
)
from nonebot.adapters.dingtalk.models.robot import RobotMessageCallback

WEBHOOK = "https://oapi.dingtalk.com/robot/sendBySession?session=test"


def _callback(data: dict[str, object]) -> RobotMessageCallback:
    return RobotMessageCallback.model_validate(data)


def _event(data: dict[str, object]) -> MessageEvent:
    frame = decode_frame(
        json.dumps(
            {
                "specVersion": SPEC_VERSION,
                "type": FrameType.CALLBACK,
                "headers": {"topic": StreamTopic.BOT_MESSAGE, "messageId": "m1"},
                "data": json.dumps(data),
            }
        )
    )
    event = parse_event(frame, "bot")
    assert isinstance(event, MessageEvent)
    return event


def _group_event(**overrides: object) -> MessageEvent:
    data: dict[str, object] = {
        "conversationType": "2",
        "conversationId": "conv-1",
        "msgId": "msg-1",
        "msgtype": "text",
        "senderStaffId": "staff-1",
        "chatbotUserId": "robot",
        "sessionWebhook": WEBHOOK,
        "sessionWebhookExpiredTime": int(time.time() * 1000) + 60_000,
        "text": {"content": "/ping"},
    }
    data.update(overrides)
    return _event(data)


def test_segment_constructors_and_validation() -> None:
    assert Text("hi").data == {"text": "hi"}
    assert At("u1").data == {"user_id": "u1", "is_all": False}
    assert At(is_all=True).data["is_all"] is True
    assert Empty().type == "empty"
    assert str(At("u1")) == "@u1"
    assert str(At(is_all=True)) == "@all"
    assert str(Empty()) == "[empty]"

    with pytest.raises(ValueError, match="Markdown requires"):
        Markdown("", "text")
    with pytest.raises(ValueError, match="non-empty user_id"):
        At()
    with pytest.raises(ValueError, match="Link requires"):
        Link("", "t", "https://x")
    with pytest.raises(ValueError, match="requires single jump or buttons"):
        ActionCard("t", "x")
    with pytest.raises(ValueError, match="either single_title"):
        ActionCard("t", "x", single_title="go", buttons=[("a", "b")])
    with pytest.raises(ValueError, match="title, messageURL and picURL"):
        FeedCard([{"title": "x"}])
    with pytest.raises(ValueError, match="card_template_id"):
        TemplateCard("", "track")


def test_card_segment_data() -> None:
    card = TemplateCard("tpl", "track", card_data={"k": 1})
    assert isinstance(card, TemplateCard)
    assert card.data == {
        "card_template_id": "tpl",
        "out_track_id": "track",
        "card_data": {"k": 1},
        "private_data": {},
    }


def test_from_callback_strips_bot_mention_prefix() -> None:
    group = Message.from_callback(
        _callback(
            {
                "conversationType": "2",
                "msgtype": "text",
                "chatbotUserId": "robot",
                "text": {"content": "@机器人  /ping later"},
            }
        )
    )
    assert group.extract_plain_text() == "/ping later"

    private = Message.from_callback(
        _callback(
            {
                "conversationType": "1",
                "msgtype": "text",
                "text": {"content": " @机器人 hi"},
            }
        )
    )
    assert private.extract_plain_text() == "hi"

    untouched = Message.from_callback(
        _callback(
            {
                "conversationType": "2",
                "msgtype": "text",
                "text": {"content": " @someone hi"},
            }
        )
    )
    assert untouched.extract_plain_text() == "@someone hi"


def test_from_callback_prepends_at_segments_and_drops_bot() -> None:
    message = Message.from_callback(
        _callback(
            {
                "conversationType": "2",
                "msgtype": "text",
                "chatbotUserId": "robot",
                "atUsers": [
                    {"dingtalkId": "robot", "staffId": "robot-staff"},
                    {"dingtalkId": "u2", "staffId": "staff-2", "unionId": "un-2"},
                ],
                "text": {"content": "hi"},
            }
        )
    )
    assert [type(seg) for seg in message] == [At, Text]
    assert message[0].data["user_id"] == "staff-2"


def test_from_callback_parses_rich_text_and_attachments() -> None:
    rich = Message.from_callback(
        _callback(
            {
                "conversationType": "2",
                "msgtype": "richText",
                "content": {
                    "richText": [
                        {"text": "  /ping"},
                        {"downloadCode": "dc-1"},
                        {"text": " tail"},
                    ]
                },
            }
        )
    )
    assert [type(seg) for seg in rich] == [Text, Image, Text]
    assert rich.extract_plain_text() == "/ping tail"
    assert rich[1].download_code == "dc-1"

    picture = Message.from_callback(
        _callback(
            {
                "conversationType": "1",
                "msgtype": "picture",
                "content": {"downloadCode": "dc-2", "pictureDownloadCode": "dc-3"},
            }
        )
    )
    assert isinstance(picture[0], Image)
    assert picture[0].download_code == "dc-2"

    video = Message.from_callback(
        _callback(
            {
                "conversationType": "1",
                "msgtype": "video",
                "content": {
                    "downloadCode": "dc-4",
                    "duration": 1200,
                    "videoType": "mp4",
                },
            }
        )
    )
    assert isinstance(video[0], Video)
    assert video[0].data["duration"] == 1200

    audio = Message.from_callback(
        _callback(
            {
                "conversationType": "1",
                "msgtype": "audio",
                "content": {"downloadCode": "dc-5", "recognition": "你好"},
            }
        )
    )
    assert isinstance(audio[0], Audio)

    unknown = Message.from_callback(_callback({"conversationType": "1", "msgtype": "interactiveCard", "content": {}}))
    assert isinstance(unknown[0], Unknown)


def test_from_callback_returns_empty_message_on_overflow() -> None:
    callback = _callback(
        {
            "conversationType": "2",
            "msgtype": "text",
            "errorCode": 20001,
            "errorMsg": "调用量超限",
            "text": {"content": "x"},
        }
    )
    assert callback.is_overflow is True
    assert list(Message.from_callback(callback)) == []


def test_overflow_event_exposes_error_and_drops_message() -> None:
    event = _event(
        {
            "conversationType": "2",
            "msgId": "msg-9",
            "msgtype": "text",
            "errorCode": 20001,
            "errorMsg": "调用量超限",
            "text": {},
        }
    )
    assert event.is_overflow is True
    assert event.error_message == "调用量超限"
    assert list(event.message) == []


def test_inbound_event_exposes_new_callback_fields() -> None:
    event = _event(
        {
            "conversationType": "1",
            "msgId": "msg-1",
            "msgtype": "text",
            "createAt": 1700000000000,
            "senderPlatform": "ios",
            "robotCode": "robot-code",
            "senderUnionId": "un-1",
            "senderStaffId": "staff-1",
            "senderCorpId": "corp-1",
            "chatbotCorpId": "corp-1",
            "atUsers": [{"dingtalkId": "u2", "staffId": "staff-2", "unionId": "un-2"}],
            "text": {"content": "hi"},
        }
    )
    assert event.create_at == 1700000000000
    assert event.sender_platform == "ios"
    assert event.robot_code == "robot-code"
    assert event.sender.union_id == "un-1"
    assert event.sender.identity == "internal"


@pytest.mark.anyio
async def test_send_text_markdown_and_at(api_factory) -> None:
    _adapter, bot, calls, _queue = api_factory([json_response(body={"errcode": 0}), json_response(body={"errcode": 0})])
    event = _group_event()
    await bot.send(event, "pong")
    assert calls[0].json == {"msgtype": "text", "text": {"content": "pong"}}

    await bot.send(
        event,
        Message([Markdown(title="标题", text="**正文**"), Text("尾巴")]),
        at_sender=True,
    )
    assert calls[1].json == {
        "msgtype": "markdown",
        "markdown": {"title": "标题", "text": "尾巴\n\n**正文**"},
        "at": {"atUserIds": ["staff-1"]},
    }


@pytest.mark.anyio
async def test_send_at_all_and_multiple_at_users(api_factory) -> None:
    _adapter, bot, calls, _queue = api_factory([json_response(body={"errcode": 0})])
    await bot.send(
        _group_event(),
        Message(
            [
                At(user_id="u1"),
                At(user_id="u1"),
                At(user_id="u2"),
                At(is_all=True),
                Text("hi"),
            ]
        ),
    )
    assert calls[0].json["at"] == {"atUserIds": ["u1", "u2"], "isAtAll": True}


@pytest.mark.anyio
async def test_send_link_action_card_feed_card_and_empty(api_factory) -> None:
    _adapter, bot, calls, _queue = api_factory([json_response(body={"errcode": 0})] * 4)
    event = _group_event()
    await bot.send(
        event,
        Link(text="描述", title="标题", message_url="https://x", pic_url="https://p"),
    )
    assert calls[0].json == {
        "msgtype": "link",
        "link": {
            "text": "描述",
            "title": "标题",
            "messageUrl": "https://x",
            "picUrl": "https://p",
        },
    }

    await bot.send(
        event,
        ActionCard(title="t", text="x", single_title="查看", single_url="https://x"),
    )
    assert calls[1].json == {
        "msgtype": "actionCard",
        "actionCard": {
            "title": "t",
            "text": "x",
            "singleTitle": "查看",
            "singleURL": "https://x",
        },
    }

    await bot.send(
        event,
        ActionCard(title="t", text="x", buttons=[("确认", "https://ok")], btn_orientation="1"),
    )
    assert calls[2].json["actionCard"]["btns"] == [{"title": "确认", "actionURL": "https://ok"}]
    assert calls[2].json["actionCard"]["btnOrientation"] == "1"

    await bot.send(event, Empty())
    assert calls[3].json == {"msgtype": "empty"}

    feed = FeedCard(links=[{"title": "t", "messageURL": "https://x", "picURL": "https://p"}])
    _adapter, bot, calls, _queue = api_factory([json_response(body={"errcode": 0})])
    await bot.send(_group_event(), feed)
    assert calls[0].json == {
        "msgtype": "feedCard",
        "feedCard": {"links": feed.data["links"]},
    }


@pytest.mark.anyio
async def test_send_rejects_unsupported_reply_shapes(api_factory) -> None:
    _adapter, bot, calls, _queue = api_factory([])
    event = _group_event()
    with pytest.raises(ValueError, match="at most one non-text"):
        await bot.send(event, Message([Empty(), Link("a", "b", "https://x")]))
    with pytest.raises(ValueError, match="Markdown replies cannot be combined"):
        await bot.send(event, Message([Markdown("t", "x"), Text("y"), Empty()]))
    with pytest.raises(ValueError, match="empty text reply"):
        await bot.send(event, Message([At(user_id="u1")]))
    with pytest.raises(ValueError, match="Session replies support"):
        await bot.send(event, Message([Image(download_code="dc")]))
    with pytest.raises(TypeError, match="Unsupported DingTalk send options"):
        await bot.send(event, "hi", at_all=True)
    assert calls == []


@pytest.mark.anyio
async def test_send_requires_a_live_session_webhook(api_factory) -> None:
    _adapter, bot, _calls, _queue = api_factory([])
    with pytest.raises(ValueError, match="no session webhook"):
        await bot.send(_group_event(sessionWebhook=None), "hi")
    with pytest.raises(ValueError, match="expired"):
        await bot.send(_group_event(sessionWebhookExpiredTime=int(time.time() * 1000) - 1000), "hi")
    other = _group_event()
    other.self_id = "other-bot"
    with pytest.raises(ValueError, match="different bot"):
        await bot.send(other, "hi")


@pytest.mark.anyio
async def test_send_delivers_card_through_template_card_endpoint(api_factory) -> None:
    _adapter, bot, calls, _queue = api_factory(
        [
            json_response(
                body={
                    "success": True,
                    "result": {
                        "outTrackId": "track-1",
                        "deliverResults": [{"success": True}],
                    },
                }
            )
        ]
    )
    await bot.send(
        _group_event(),
        TemplateCard("tpl-1", "track-1", card_data={"title": "公告"}),
    )
    assert calls[0].url.path == "/v1.0/card/instances/createAndDeliver"
    assert calls[0].json["openSpaceId"] == "dtv1.card//IM_GROUP.conv-1"
    assert calls[0].json["imGroupOpenDeliverModel"] == {"robotCode": "bot"}
    assert calls[0].json["callbackType"] == "STREAM"

    _adapter, bot, calls, _queue = api_factory([])
    with pytest.raises(ValueError, match="separate message"):
        await bot.send(_group_event(), Message([TemplateCard("tpl", "t"), Text("x")]))


@pytest.mark.anyio
async def test_send_delivers_outbound_media_proactively(api_factory) -> None:
    _adapter, bot, calls, _queue = api_factory(
        [
            json_response(body={"errcode": 0, "media_id": "media-1"}),
            json_response(body={"processQueryKey": "qk"}),
        ]
    )
    await bot.send(_group_event(), File(b"data", name="a.txt", file_type="txt"))
    assert calls[0].url.path == "/media/upload"
    assert calls[1].url.path == "/v1.0/robot/groupMessages/send"
    assert calls[1].json["msgKey"] == "sampleFile"
    assert calls[1].json["msgParam"] == json.dumps(
        {"mediaId": "media-1", "fileName": "a.txt", "fileType": "txt"},
        ensure_ascii=False,
    )


@pytest.mark.anyio
@pytest.mark.parametrize(
    "parts",
    [
        [Markdown("t", "body"), Link("t", "b", "https://example.test")],
        [Text("body"), Empty()],
        [Link("t", "b", "https://example.test"), At("u")],
    ],
)
async def test_reject_lossy_replies(api_factory, parts):
    _, bot, calls, _ = api_factory([])
    with pytest.raises(ValueError, match="cannot be combined"):
        await bot.send(_group_event(), Message(parts))
    assert not calls


@pytest.mark.anyio
async def test_reply_normalization_and_mentions(api_factory):
    _, bot, calls, _ = api_factory([json_response(body={"errcode": 0})] * 2)
    event = _group_event()
    original = Message("hi")
    await bot.send(event, original, at_sender=True)
    assert len(original) == 1
    assert calls[0].json["at"] == {"atUserIds": ["staff-1"]}
    await bot.send(event, Message.template("hello"))
    assert calls[1].json["text"] == {"content": "hello"}
    assert Message.template("{uid:at}").format(uid="user")[0].data["user_id"] == "user"
    with pytest.raises(ValueError, match="cannot be combined"):
        await bot.send(event, Empty(), at_sender=True)
    with pytest.raises(TypeError, match="DingTalk message"):
        await bot.send(event, object())


@pytest.mark.anyio
@pytest.mark.parametrize(
    "options",
    [
        {"single_title": "go", "single_url": "https://one"},
        {"buttons": [("first", "https://one"), ("second", "https://two")]},
    ],
)
async def test_action_card_round_trip_and_proactive_payload(api_factory, options):
    from nonebot.compat import type_validate_python

    card = ActionCard("t", "body", **options)
    serialized = json.dumps([{"type": card.type, "data": card.data}])
    restored = type_validate_python(Message, json.loads(serialized))
    _, bot, calls, _ = api_factory([json_response(body={"errcode": 0}), json_response(body={"processQueryKey": "q"})])
    await bot.send(_group_event(), restored)
    await bot.send_group_message("g", ActionCard("t", "body", **options))
    payload = calls[0].json["actionCard"]
    assert json.loads(calls[1].json["msgParam"]) == payload
    if "buttons" in options:
        assert payload["btns"] == [
            {"title": "first", "actionURL": "https://one"},
            {"title": "second", "actionURL": "https://two"},
        ]
    else:
        assert payload["singleURL"] == "https://one"


@pytest.mark.anyio
@pytest.mark.parametrize(
    "options",
    [
        {"buttons": []},
        {"buttons": [("x", "y")], "single_url": "orphan"},
        {"buttons": [{"title": "x", "actionURL": "y"}]},
    ],
)
async def test_invalid_action_cards_fail_before_delivery(api_factory, options):
    _, bot, calls, _ = api_factory([])
    with pytest.raises(ValueError, match=r"ActionCard|button"):
        await bot.send_group_message("g", ActionCard("t", "body", **options))
    assert not calls


@pytest.mark.anyio
async def test_organization_permissions_are_independent_of_conversation(api_factory):
    from nonebot.adapters.dingtalk import EXTERNAL, GROUP, INTERNAL

    _, bot, _, _ = api_factory([])
    private = _group_event(conversationType="1", senderCorpId="ours", chatbotCorpId="ours")
    external = _group_event(senderCorpId="theirs", chatbotCorpId="ours")
    assert await INTERNAL(bot, private)
    assert not await GROUP(bot, private)
    assert await GROUP(bot, external)
    assert await EXTERNAL(bot, external)
    assert not await INTERNAL(bot, external)
    assert not await INTERNAL(bot, _group_event())


@pytest.mark.anyio
async def test_matcher_template_uses_current_state(api_factory):
    from nonebot.matcher import Matcher

    _, bot, calls, _ = api_factory([json_response(body={"errcode": 0})])
    matcher = Matcher()
    matcher.state["recipient"] = "user-1"
    with matcher.ensure_context(bot, _group_event()):
        await matcher.send(Message.template("hello {recipient:at}"))
    assert calls[0].json["at"] == {"atUserIds": ["user-1"]}
    assert calls[0].json["text"] == {"content": "hello "}


def test_template_uses_segment_constructors():
    links = [{"title": "read", "messageURL": "https://x", "picURL": "https://p"}]
    for name, value, expected in [
        ("at", "user", At("user")),
        ("text", "hi", Text("hi")),
        ("file", "id", File("id")),
        ("image", "id", Image("id")),
        ("feed_card", links, FeedCard(links)),
    ]:
        assert Message.template("{value:" + name + "}").format(value=value) == Message(expected)


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("message", "key", "params"),
    [
        (Message([Text("a"), Text("b")]), "sampleText", {"content": "ab"}),
        (Markdown("t", "body"), "sampleMarkdown", {"title": "t", "text": "body"}),
        (
            Message(Link("body", "t", "https://x")),
            "sampleLink",
            {"title": "t", "text": "body", "messageUrl": "https://x"},
        ),
        (Image("https://x"), "sampleImageMsg", {"photoURL": "https://x"}),
    ],
)
async def test_proactive_segments(api_factory, message, key, params):
    _, bot, calls, _ = api_factory([json_response(body={"processQueryKey": "key"})])
    await bot.send_group_message("group", message, cool_app_code="app")
    assert calls[0].json["coolAppCode"] == "app"
    assert calls[0].json["msgKey"] == key
    assert json.loads(calls[0].json["msgParam"]) == params


@pytest.mark.anyio
async def test_proactive_errors_precede_upload(api_factory):
    _, bot, calls, _ = api_factory([])
    for message in (Message(), At("user"), Image(download_code="dc"), Message([Text("x"), File(b"file")])):
        with pytest.raises(ValueError, match=r"content|Unsupported|separately"):
            await bot.send_private_message(["user"], message)
    with pytest.raises(ValueError, match="either message"):
        await bot.call_api("send_message", group_id="g", message=File(b"file"), msg_key="other")
    with pytest.raises(ValueError, match="duration"):
        Audio(b"clip")
    with pytest.raises(ValueError, match="media reference"):
        Video(b"clip", duration=1, cover=" ")
    assert not calls


@pytest.mark.anyio
async def test_private_video_reply_uploads_cover(api_factory):
    _, bot, calls, _ = api_factory(
        [
            json_response(body={"errcode": 0, "media_id": "video"}),
            json_response(body={"errcode": 0, "media_id": "cover"}),
            json_response(body={"processQueryKey": "q"}),
        ]
    )
    await bot.send(_group_event(conversationType="1", sessionWebhook=None), Video(b"clip", duration=4, cover=b"png"))
    assert calls[2].json["userIds"] == ["staff-1"]
    assert json.loads(calls[2].json["msgParam"]) == {
        "videoMediaId": "video",
        "picMediaId": "cover",
        "duration": "4",
        "videoType": "mp4",
    }
