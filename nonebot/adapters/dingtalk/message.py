"""DingTalk messages and segments."""

from collections.abc import Iterable, Sequence
from pathlib import Path
import re
from typing import Any, ClassVar, Literal, Self

from nonebot.adapters import Message as BaseMessage
from nonebot.adapters import MessageSegment as BaseMessageSegment
from nonebot.adapters import MessageTemplate

from .models.robot import RobotMessageCallback

_BOT_MENTION_PREFIX = re.compile(r"^\s*@机器人\s*")


MediaSource = bytes | Path | str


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
        if isinstance(self, (Text, Markdown)):
            return self.data["text"]
        if isinstance(self, At):
            if self.data.get("is_all"):
                return "@all"
            user_id = self.data.get("user_id")
            return f"@{user_id}" if user_id else "@"
        return f"[{self.type}]"


class Text(MessageSegment):
    kind = "text"

    def __init__(self, text: str) -> None:
        super().__init__(text=text)


class Markdown(MessageSegment):
    """A Markdown message."""

    kind = "markdown"

    def __init__(self, title: str, text: str) -> None:
        if not title or not text:
            raise ValueError("Markdown requires non-empty title and text.")
        super().__init__(title=title, text=text)


class At(MessageSegment):
    """Mention a staff member or everyone."""

    kind = "at"

    def __init__(self, user_id: str | None = None, *, is_all: bool = False) -> None:
        if not is_all and (not isinstance(user_id, str) or not user_id.strip()):
            raise ValueError("At requires a non-empty user_id or is_all=True.")
        super().__init__(
            user_id=user_id.strip() if isinstance(user_id, str) else None,
            is_all=bool(is_all),
        )


class TemplateCard(MessageSegment):
    """A template card with Stream callbacks."""

    kind = "card"

    def __init__(
        self,
        card_template_id: str,
        out_track_id: str,
        *,
        card_data: dict[str, Any] | None = None,
        private_data: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        if not isinstance(card_template_id, str) or not card_template_id.strip():
            raise ValueError("TemplateCard requires a non-empty card_template_id.")
        if not isinstance(out_track_id, str) or not out_track_id.strip():
            raise ValueError("TemplateCard requires a non-empty out_track_id.")
        super().__init__(
            card_template_id=card_template_id.strip(),
            out_track_id=out_track_id.strip(),
            card_data=card_data or {},
            private_data=private_data or {},
        )


class Link(MessageSegment):
    """A standalone link."""

    kind = "link"

    def __init__(
        self,
        text: str,
        title: str,
        message_url: str,
        *,
        pic_url: str | None = None,
    ) -> None:
        if not text or not title or not message_url:
            raise ValueError("Link requires non-empty text, title and message_url.")
        super().__init__(text=text, title=title, message_url=message_url, pic_url=pic_url)

    def to_payload(self) -> dict[str, str]:
        payload = {"text": self.data["text"], "title": self.data["title"], "messageUrl": self.data["message_url"]}
        if self.data["pic_url"]:
            payload["picUrl"] = self.data["pic_url"]
        return payload


class ActionCard(MessageSegment):
    """An action card with one link or independent buttons."""

    kind = "action_card"

    def __init__(
        self,
        title: str,
        text: str,
        *,
        single_title: str | None = None,
        single_url: str | None = None,
        buttons: Sequence[tuple[str, str]] | None = None,
        btn_orientation: Literal["0", "1"] = "0",
    ) -> None:
        if not title or not text:
            raise ValueError("ActionCard requires non-empty title and text.")
        whole = single_title is not None or single_url is not None
        if whole and buttons is not None:
            raise ValueError("ActionCard takes either single_title/single_url or buttons.")
        if whole and not (single_title and single_url):
            raise ValueError("ActionCard single jump requires title and URL.")
        if not whole and not buttons:
            raise ValueError("ActionCard requires single jump or buttons.")
        if buttons and any(
            not isinstance(button, (tuple, list))
            or len(button) != 2
            or not all(isinstance(item, str) and item.strip() for item in button)
            for button in buttons
        ):
            raise ValueError("Each button requires a title and URL.")
        if btn_orientation not in ("0", "1"):
            raise ValueError("btn_orientation must be '0' or '1'.")
        super().__init__(
            title=title,
            text=text,
            single_title=single_title,
            single_url=single_url,
            buttons=list(buttons) if buttons else None,
            btn_orientation=btn_orientation,
        )

    def to_payload(self) -> dict[str, Any]:
        payload = {"title": self.data["title"], "text": self.data["text"]}
        if self.data["buttons"]:
            payload["btnOrientation"] = self.data["btn_orientation"]
            payload["btns"] = [{"title": title, "actionURL": url} for title, url in self.data["buttons"]]
        else:
            payload["singleTitle"] = self.data["single_title"]
            payload["singleURL"] = self.data["single_url"]
        return payload


class FeedCard(MessageSegment):
    """A standalone feed card."""

    kind = "feed_card"

    def __init__(self, links: Sequence[dict[str, str]]) -> None:
        if not links or not all(
            isinstance(item, dict) and item.get("title") and item.get("messageURL") and item.get("picURL")
            for item in links
        ):
            raise ValueError("FeedCard requires links with title, messageURL and picURL.")
        super().__init__(links=[dict(item) for item in links])


class Empty(MessageSegment):
    """A reply that produces no visible message."""

    kind = "empty"


def _validate_source(source: MediaSource) -> None:
    if not isinstance(source, (bytes, Path, str)) or (isinstance(source, str) and not source.strip()):
        raise ValueError("Expected bytes, a Path or a non-empty media reference.")


class Attachment(MessageSegment):
    def __init__(self, source: MediaSource | None = None, *, name: str | None = None, **data: Any) -> None:
        if source is not None:
            _validate_source(source)
            if isinstance(self, (Audio, Video)) and (type(data.get("duration")) is not int or data["duration"] <= 0):
                raise ValueError("Outbound audio and video require a positive duration.")
            data["source"] = source
            if isinstance(source, Path):
                name = name or source.name
        super().__init__(name=name, **data)

    @property
    def is_outbound(self) -> bool:
        return "source" in self.data

    @property
    def download_code(self) -> str | None:
        return self.data.get("download_code")

    @property
    def name(self) -> str | None:
        return self.data.get("name")

    @property
    def size(self) -> int | None:
        value = self.data.get("size")
        return value if type(value) is int else None


class Image(Attachment):
    kind = "image"


class File(Attachment):
    kind = "file"

    def __init__(
        self, source: MediaSource | None = None, *, name: str | None = None, file_type: str | None = None, **data: Any
    ) -> None:
        super().__init__(source, name=name, **data)
        if source is not None:
            self.data["name"] = self.name or "file.bin"
            self.data["file_type"] = file_type or Path(self.data["name"]).suffix.lstrip(".") or "bin"


class Audio(Attachment):
    kind = "audio"

    def __init__(
        self, source: MediaSource | None = None, *, duration: int | None = None, name: str | None = None, **data: Any
    ) -> None:
        super().__init__(source, duration=duration, name=name, **data)


class Video(Attachment):
    kind = "video"

    def __init__(
        self,
        source: MediaSource | None = None,
        *,
        duration: int | None = None,
        name: str | None = None,
        cover: MediaSource | None = None,
        video_type: str | None = None,
        **data: Any,
    ) -> None:
        if cover is not None:
            _validate_source(cover)
        super().__init__(source, name=name, duration=duration, cover=cover, video_type=video_type, **data)


class Unknown(MessageSegment):
    kind = "unknown"


SEGMENT_TYPES = {
    cls.kind: cls
    for cls in (
        Text,
        Markdown,
        At,
        TemplateCard,
        Link,
        ActionCard,
        FeedCard,
        Empty,
        Image,
        File,
        Audio,
        Video,
        Unknown,
    )
}


class Message(BaseMessage[MessageSegment]):
    @classmethod
    def template(cls, format_string: str | BaseMessage) -> MessageTemplate[Self]:
        template = super().template(format_string)
        for segment in (Text, At, FeedCard, File, Image):
            template.add_format_spec(segment, segment.kind)
        return template

    @classmethod
    def get_segment_class(cls) -> type[MessageSegment]:
        return MessageSegment

    @staticmethod
    def _construct(msg: str) -> Iterable[MessageSegment]:
        yield Text(msg)

    @classmethod
    def from_callback(cls, callback: RobotMessageCallback) -> "Message":
        if callback.is_overflow:
            return cls()

        content = callback.content
        group = callback.conversation_type == "2"
        segments = cls()

        for user in callback.mentions:
            if callback.chatbot_user_id and user.id == callback.chatbot_user_id:
                continue
            if user_id := user.staff_id or user.id:
                segments.append(At(user_id=user_id))

        if callback.msgtype == "text":
            text = _BOT_MENTION_PREFIX.sub("", callback.text.get("content", ""), count=1)
            segments.append(Text(text.lstrip() if group else text))
            return segments

        if callback.msgtype == "richText":
            items = content.get("richText")
            if not isinstance(items, list):
                segments.append(Unknown(msgtype=callback.msgtype, content=content))
                return segments
            first_text = True
            for item in items:
                if not isinstance(item, dict):
                    continue
                if isinstance(text := item.get("text"), str):
                    segments.append(Text(text.lstrip() if group and first_text else text))
                    first_text = False
                elif code := item.get("downloadCode") or item.get("pictureDownloadCode"):
                    segments.append(Image(download_code=code))
                else:
                    segments.append(Unknown(content=item))
            return segments or cls(Unknown(msgtype=callback.msgtype, content=content))

        if segment := {
            "picture": Image,
            "file": File,
            "audio": Audio,
            "video": Video,
        }.get(callback.msgtype):
            segments.append(
                segment(
                    download_code=content.get("downloadCode") or content.get("pictureDownloadCode"),
                    name=content.get("fileName"),
                    size=content.get("fileSize"),
                    duration=content.get("duration"),
                    recognition=content.get("recognition"),
                    video_type=content.get("videoType"),
                )
            )
            return segments

        segments.append(Unknown(msgtype=callback.msgtype, content=content))
        return segments
