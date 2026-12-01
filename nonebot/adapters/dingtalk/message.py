"""DingTalk message sequence and its typed segments."""

from collections.abc import Iterable
from typing import Any, ClassVar, Literal

from nonebot.adapters import Message as BaseMessage
from nonebot.adapters import MessageSegment as BaseMessageSegment

from .models.robot import RobotCallback


class MessageSegment(BaseMessageSegment["Message"]):
    kind: ClassVar[str]

    def __init__(self, **data: Any) -> None:
        super().__init__(self.kind, data)

    @classmethod
    def _validate(cls, value):
        if isinstance(value, dict):
            segment = SEGMENT_TYPES.get(value.get("type"))
            if segment is None or not issubclass(segment, cls):
                raise ValueError("Unknown DingTalk segment type.")
            return segment(**value.get("data", {}))
        return super()._validate(value)

    @classmethod
    def get_message_class(cls) -> type["Message"]:
        return Message

    def is_text(self) -> bool:
        return isinstance(self, Text)

    def __str__(self) -> str:
        return self.data["text"] if self.is_text() else f"[{self.type}]"


class Text(MessageSegment):
    kind = "text"

    def __init__(self, text: str) -> None:
        super().__init__(text=text)


class Card(MessageSegment):
    """One A2UI card, defined by an ordered array of v1.0 messages."""

    kind = "card"

    def __init__(
        self,
        messages: list[dict[str, Any]],
        summary: str,
        annotations: list[dict[str, str]] | None = None,
        flow_status: Literal["PROCESSING", "FINISH", "CONFIRMING"] = "FINISH",
    ) -> None:
        if (
            not isinstance(messages, list)
            or not messages
            or not all(
                isinstance(item, dict) and item.get("version") == "v1.0"
                for item in messages
            )
        ):
            raise ValueError("Expected a non-empty array of A2UI v1.0 messages.")
        super().__init__(
            messages=messages,
            summary=summary,
            annotations=annotations or [],
            flow_status=flow_status,
        )


class Attachment(MessageSegment):
    @property
    def download_code(self) -> str | None:
        return self.data.get("download_code")


class Image(Attachment):
    kind = "image"


class File(Attachment):
    kind = "file"


class Audio(Attachment):
    kind = "audio"


class Video(Attachment):
    kind = "video"


class Unknown(MessageSegment):
    kind = "unknown"


SEGMENT_TYPES = {
    cls.kind: cls for cls in (Text, Card, Image, File, Audio, Video, Unknown)
}


class Message(BaseMessage[MessageSegment]):
    @classmethod
    def get_segment_class(cls) -> type[MessageSegment]:
        return MessageSegment

    @staticmethod
    def _construct(msg: str) -> Iterable[MessageSegment]:
        yield Text(msg)

    @classmethod
    def from_callback(cls, callback: RobotCallback) -> "Message":
        content = callback.content
        group = callback.conversation_type == "2"
        if callback.msgtype == "text":
            text = callback.text.get("content", "")
            return cls(Text(text.lstrip() if group else text))
        segments = cls()
        if callback.msgtype == "richText":
            first_text = True
            items = content.get("richText")
            if not isinstance(items, list):
                return cls(Unknown(msgtype=callback.msgtype, content=content))
            for item in items:
                if not isinstance(item, dict):
                    continue
                if isinstance(text := item.get("text"), str):
                    segments.append(
                        Text(text.lstrip() if group and first_text else text)
                    )
                    first_text = False
                elif code := item.get("downloadCode") or item.get(
                    "pictureDownloadCode"
                ):
                    segments.append(Image(download_code=code))
                else:
                    segments.append(Unknown(content=item))
        elif segment := {
            "picture": Image,
            "file": File,
            "audio": Audio,
            "video": Video,
        }.get(callback.msgtype):
            segments.append(
                segment(
                    download_code=content.get("downloadCode")
                    or content.get("pictureDownloadCode"),
                    name=content.get("fileName"),
                    size=content.get("fileSize"),
                    duration=content.get("duration"),
                    recognition=content.get("recognition"),
                    video_type=content.get("videoType"),
                )
            )
        return segments or cls(Unknown(msgtype=callback.msgtype, content=content))
