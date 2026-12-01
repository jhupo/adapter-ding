import pytest

from nonebot.adapters.dingtalk.message import (
    Audio,
    File,
    Image,
    Message,
    Text,
    Unknown,
    Video,
)
from nonebot.adapters.dingtalk.models.robot import RobotCallback


def parse(body):
    return Message.from_callback(RobotCallback.model_validate(body))


def test_framework_message_validation_preserves_types():
    from pydantic import TypeAdapter

    message = TypeAdapter(Message).validate_python(
        [
            {"type": "text", "data": {"text": "hi"}},
            {"type": "file", "data": {"download_code": "ref"}},
        ]
    )
    assert isinstance(message[0], Text)
    assert isinstance(message[1], File)
    assert message[1].download_code == "ref"


def test_invalid_rich_text_preserves_reference():
    (seg,) = parse({"msgtype": "richText", "content": {"richText": None}})
    assert isinstance(seg, Unknown)
    assert seg.data["content"] == {"richText": None}


def test_order_and_metadata(callbacks):
    parts = parse(callbacks["group"])
    assert [type(seg) for seg in parts] == [Text, Image, Text]
    assert parts.extract_plain_text() == "/ping later"
    assert parts[1].download_code == "pic"
    (file,) = parse(callbacks["file"])
    assert isinstance(file, File)
    assert (file.data["size"], file.data["name"], file.download_code) == (
        19,
        "log.txt",
        "ref",
    )


@pytest.mark.parametrize(
    ("kind", "expected"), [("audio", Audio), ("video", Video), ("other", Unknown)]
)
def test_media_types(kind, expected):
    (seg,) = parse({"msgtype": kind, "content": {"downloadCode": "d", "duration": 40}})
    assert isinstance(seg, expected)
    if kind != "other":
        assert seg.download_code == "d"
        assert seg.data["duration"] == 40
