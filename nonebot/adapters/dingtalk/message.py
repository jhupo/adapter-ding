"""DingTalk message sequence and its typed segments."""

from collections.abc import Iterable
from pathlib import Path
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
        if self.is_text():
            return self.data["text"]
        if isinstance(self, Markdown):
            return self.data["text"]
        if isinstance(self, At):
            if self.data.get("is_all"):
                return "@all"
            uid = self.data.get("user_id")
            return f"@{uid}" if uid else "@"
        return f"[{self.type}]"

    @staticmethod
    def text(text: str) -> "Text":
        return Text(text)

    @staticmethod
    def markdown(title: str, text: str) -> "Markdown":
        return Markdown(title=title, text=text)

    @staticmethod
    def at(user_id: str | None = None, *, is_all: bool = False) -> "At":
        return At(user_id=user_id, is_all=is_all)

    @staticmethod
    def card(
        messages: list[dict[str, Any]],
        summary: str,
        annotations: list[dict[str, str]] | None = None,
        flow_status: Literal["PROCESSING", "FINISH", "CONFIRMING"] = "FINISH",
    ) -> "Card":
        return Card(
            messages=messages,
            summary=summary,
            annotations=annotations,
            flow_status=flow_status,
        )

    @staticmethod
    def file(
        source: bytes | Path | str,
        *,
        name: str | None = None,
        file_type: str | None = None,
    ) -> "File":
        if isinstance(source, Path):
            resolved_name = name or source.name
            resolved_type = file_type or source.suffix.lstrip(".") or "bin"
            return File(path=str(source), name=resolved_name, file_type=resolved_type)
        if isinstance(source, bytes):
            resolved_name = name or "file.bin"
            resolved_type = (
                file_type or Path(resolved_name).suffix.lstrip(".") or "bin"
            )
            return File(content=source, name=resolved_name, file_type=resolved_type)
        resolved_name = name or "file.bin"
        resolved_type = file_type or Path(resolved_name).suffix.lstrip(".") or "bin"
        return File(media_id=source, name=resolved_name, file_type=resolved_type)

    @staticmethod
    def image(
        source: bytes | Path | str,
        *,
        name: str | None = None,
    ) -> "Image":
        if isinstance(source, Path):
            return Image(path=str(source), name=name or source.name)
        if isinstance(source, bytes):
            return Image(content=source, name=name or "image.png")
        if source.startswith(("https://", "http://")):
            return Image(url=source)
        return Image(media_id=source)


class Text(MessageSegment):
    kind = "text"

    def __init__(self, text: str) -> None:
        super().__init__(text=text)


class Markdown(MessageSegment):
    """DingTalk Markdown reply segment."""

    kind = "markdown"

    def __init__(self, title: str, text: str) -> None:
        if not title or not text:
            raise ValueError("Markdown requires non-empty title and text.")
        super().__init__(title=title, text=text)


class At(MessageSegment):
    """DingTalk @mention segment for staff IDs or @all."""

    kind = "at"

    def __init__(self, user_id: str | None = None, *, is_all: bool = False) -> None:
        if not is_all and (not isinstance(user_id, str) or not user_id.strip()):
            raise ValueError("At requires a non-empty user_id or is_all=True.")
        super().__init__(
            user_id=user_id.strip() if isinstance(user_id, str) else None,
            is_all=bool(is_all),
        )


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

    @property
    def name(self) -> str | None:
        return self.data.get("name")

    @property
    def size(self) -> int | None:
        val = self.data.get("size")
        return int(val) if isinstance(val, int) else None


class Image(Attachment):
    kind = "image"

    @property
    def is_outbound(self) -> bool:
        return any(
            self.data.get(k) is not None for k in ("content", "path", "media_id", "url")
        )


class File(Attachment):
    kind = "file"

    @property
    def is_outbound(self) -> bool:
        return any(
            self.data.get(k) is not None for k in ("content", "path", "media_id")
        )


class Audio(Attachment):
    kind = "audio"


class Video(Attachment):
    kind = "video"


class Unknown(MessageSegment):
    kind = "unknown"


SEGMENT_TYPES = {
    cls.kind: cls
    for cls in (Text, Markdown, At, Card, Image, File, Audio, Video, Unknown)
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
