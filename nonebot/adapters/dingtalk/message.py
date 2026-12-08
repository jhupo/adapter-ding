"""钉钉消息序列与全部消息段。"""

from collections.abc import Iterable, Sequence
from pathlib import Path
import re
from typing import Any, ClassVar, Literal

from nonebot.adapters import Message as BaseMessage
from nonebot.adapters import MessageSegment as BaseMessageSegment

from .models.robot import RobotCallback

_BOT_MENTION_PREFIX = re.compile(r"^\s*@机器人\s*")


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
        card_template_id: str,
        out_track_id: str,
        *,
        card_data: dict[str, Any] | None = None,
        private_data: dict[str, Any] | None = None,
    ) -> "Card":
        return Card(
            card_template_id,
            out_track_id,
            card_data=card_data,
            private_data=private_data,
        )

    @staticmethod
    def link(
        text: str,
        title: str,
        message_url: str,
        *,
        pic_url: str | None = None,
    ) -> "Link":
        return Link(text=text, title=title, message_url=message_url, pic_url=pic_url)

    @staticmethod
    def action_card(
        title: str,
        text: str,
        *,
        single_title: str | None = None,
        single_url: str | None = None,
        buttons: Sequence[tuple[str, str]] | None = None,
        btn_orientation: Literal["0", "1"] = "0",
    ) -> "ActionCard":
        return ActionCard(
            title=title,
            text=text,
            single_title=single_title,
            single_url=single_url,
            buttons=buttons,
            btn_orientation=btn_orientation,
        )

    @staticmethod
    def feed_card(links: Sequence[dict[str, str]]) -> "FeedCard":
        return FeedCard(links=links)

    @staticmethod
    def empty() -> "Empty":
        return Empty()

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
    """钉钉 Markdown 回复段。"""

    kind = "markdown"

    def __init__(self, title: str, text: str) -> None:
        if not title or not text:
            raise ValueError("Markdown requires non-empty title and text.")
        super().__init__(title=title, text=text)


class At(MessageSegment):
    """钉钉 @ 段：staffId 或 @所有人。"""

    kind = "at"

    def __init__(self, user_id: str | None = None, *, is_all: bool = False) -> None:
        if not is_all and (not isinstance(user_id, str) or not user_id.strip()):
            raise ValueError("At requires a non-empty user_id or is_all=True.")
        super().__init__(
            user_id=user_id.strip() if isinstance(user_id, str) else None,
            is_all=bool(is_all),
        )


class Card(MessageSegment):
    """新版卡片平台的模板卡片（回调固定走 Stream）。"""

    kind = "card"

    def __init__(
        self,
        card_template_id: str,
        out_track_id: str,
        *,
        card_data: dict[str, Any] | None = None,
        private_data: dict[str, Any] | None = None,
    ) -> None:
        if not isinstance(card_template_id, str) or not card_template_id.strip():
            raise ValueError("Card requires a non-empty card_template_id.")
        if not isinstance(out_track_id, str) or not out_track_id.strip():
            raise ValueError("Card requires a non-empty out_track_id.")
        super().__init__(
            card_template_id=card_template_id.strip(),
            out_track_id=out_track_id.strip(),
            card_data=card_data or {},
            private_data=private_data or {},
        )


class Link(MessageSegment):
    """链接消息段（不支持 @人）。"""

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
        super().__init__(
            text=text, title=title, message_url=message_url, pic_url=pic_url
        )


class ActionCard(MessageSegment):
    """整体跳转或独立跳转的 actionCard 消息段（不支持 @人）。"""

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
        if whole and buttons:
            raise ValueError(
                "ActionCard takes either single_title/single_url or buttons."
            )
        if whole and not (single_title and single_url):
            raise ValueError("ActionCard single jump requires title and URL.")
        if not whole and not buttons:
            raise ValueError("ActionCard requires single jump or buttons.")
        if btn_orientation not in ("0", "1"):
            raise ValueError("btn_orientation must be '0' or '1'.")
        super().__init__(
            title=title,
            text=text,
            single_title=single_title,
            single_url=single_url,
            buttons=[
                {"title": button_title, "actionURL": action_url}
                for button_title, action_url in (buttons or ())
            ],
            btn_orientation=btn_orientation,
        )


class FeedCard(MessageSegment):
    """feedCard 消息段（不支持 @人）。"""

    kind = "feed_card"

    def __init__(self, links: Sequence[dict[str, str]]) -> None:
        if not links or not all(
            isinstance(item, dict)
            and item.get("title")
            and item.get("messageURL")
            and item.get("picURL")
            for item in links
        ):
            raise ValueError(
                "FeedCard requires links with title, messageURL and picURL."
            )
        super().__init__(links=[dict(item) for item in links])


class Empty(MessageSegment):
    """空消息段：回复 `{"msgtype": "empty"}`，不产生可见消息。"""

    kind = "empty"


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
    for cls in (
        Text,
        Markdown,
        At,
        Card,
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
    def get_segment_class(cls) -> type[MessageSegment]:
        return MessageSegment

    @staticmethod
    def _construct(msg: str) -> Iterable[MessageSegment]:
        yield Text(msg)

    @classmethod
    def from_callback(cls, callback: RobotCallback) -> "Message":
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
            text = _BOT_MENTION_PREFIX.sub(
                "", callback.text.get("content", ""), count=1
            )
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
            return segments or cls(Unknown(msgtype=callback.msgtype, content=content))

        if segment := {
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
            return segments

        segments.append(Unknown(msgtype=callback.msgtype, content=content))
        return segments
