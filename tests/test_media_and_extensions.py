"""Tests for Markdown/At replies, media upload/download, size guards, and perms."""

import json
import time

from nonebot.drivers import Response
import pytest

from nonebot.adapters.dingtalk import (
    GROUP,
    GROUP_ADMIN,
    PRIVATE,
    Adapter,
    Bot,
    Message,
    MessageSegment,
)
from nonebot.adapters.dingtalk.config import BotInfo
from nonebot.adapters.dingtalk.event import GroupMessageEvent, PrivateMessageEvent
from nonebot.adapters.dingtalk.message import File
from nonebot.adapters.dingtalk.models.robot import Conversation, Sender


def _make_group_event(*, is_admin: bool = False) -> GroupMessageEvent:
    return GroupMessageEvent(
        self_id="bot",
        sender=Sender(id="staff1", staff_id="staff1", is_admin=is_admin),
        conversation=Conversation(kind="group", id="cid1", name="Ops"),
        msg_id="m1",
        msgtype="text",
        message=Message("hi"),
        mentioned=True,
        session_webhook="https://oapi.dingtalk.com/robot/sendBySession?session=test",
        expires_at=int(time.time() * 1000) + 60000,
    )


def _make_private_event() -> PrivateMessageEvent:
    return PrivateMessageEvent(
        self_id="bot",
        sender=Sender(id="staff1", staff_id="staff1"),
        conversation=Conversation(kind="private", id="cid_p"),
        msg_id="m2",
        msgtype="text",
        message=Message("hi"),
        mentioned=False,
        session_webhook="https://oapi.dingtalk.com/robot/sendBySession?session=test",
        expires_at=int(time.time() * 1000) + 60000,
    )


@pytest.mark.anyio
async def test_markdown_and_at_sender_reply(driver_factory, monkeypatch):
    driver = driver_factory([])
    bot = Bot(Adapter(driver), BotInfo(client_id="bot", client_secret="test"))
    sent_payloads: list[dict] = []

    async def request(setup):
        sent_payloads.append(setup.json)
        return Response(200, content=b'{"errcode":0,"errmsg":"ok"}')

    monkeypatch.setattr(driver, "request", request)
    event = _make_group_event()

    msg = MessageSegment.at("staff2") + MessageSegment.markdown("Title", "**bold**")
    await bot.send(event, msg, at_sender=True)
    assert sent_payloads[-1] == {
        "msgtype": "markdown",
        "markdown": {"title": "Title", "text": "**bold**"},
        "at": {"atUserIds": ["staff2", "staff1"]},
    }

    await bot.send(event, MessageSegment.text("done") + MessageSegment.at(is_all=True))
    assert sent_payloads[-1] == {
        "msgtype": "text",
        "text": {"content": "done"},
        "at": {"isAtAll": True},
    }


@pytest.mark.anyio
async def test_upload_and_send_file_and_image(driver_factory, monkeypatch, tmp_path):
    driver = driver_factory([])
    bot = Bot(Adapter(driver), BotInfo(client_id="bot", client_secret="test"))
    calls: list[tuple[str, object]] = []

    async def request(setup):
        if setup.url.path == "/v1.0/oauth2/accessToken":
            return Response(200, content=b'{"accessToken":"tok","expireIn":7200}')
        if setup.url.path == "/media/upload":
            calls.append(("upload", dict(setup.url.query)))
            return Response(
                200, content=b'{"errcode":0,"errmsg":"ok","media_id":"@media123"}'
            )
        if setup.url.path == "/v1.0/robot/groupMessages/send":
            calls.append(("group_send", setup.json))
            return Response(200, content=b'{"processQueryKey":"q1"}')
        if setup.url.path == "/v1.0/robot/oToMessages/batchSend":
            calls.append(("private_send", setup.json))
            return Response(200, content=b'{"processQueryKey":"q2"}')
        raise AssertionError(f"Unexpected URL {setup.url}")

    monkeypatch.setattr(driver, "request", request)

    sample = tmp_path / "report.pdf"
    sample.write_bytes(b"%PDF-1.4 sample")

    await bot.send(_make_group_event(), MessageSegment.file(sample))
    assert calls[0] == ("upload", {"access_token": "tok", "type": "file"})
    assert calls[1][0] == "group_send"
    assert calls[1][1]["msgKey"] == "sampleFile"
    assert json.loads(calls[1][1]["msgParam"]) == {
        "mediaId": "@media123",
        "fileName": "report.pdf",
        "fileType": "pdf",
    }

    await bot.send(
        _make_private_event(),
        MessageSegment.image("https://cdn.example.com/pic.png"),
    )
    assert calls[2][0] == "private_send"
    assert calls[2][1]["msgKey"] == "sampleImageMsg"
    assert json.loads(calls[2][1]["msgParam"]) == {
        "photoURL": "https://cdn.example.com/pic.png"
    }

    # Voice upload limit (2MB) is enforced locally before any HTTP call.
    with pytest.raises(ValueError, match="exceeds limit"):
        await bot.upload_media(
            b"x" * (2 * 1024 * 1024 + 1), "a.amr", media_type="voice"
        )

    # Ambiguous target (both group_id and user_ids) fails fast before uploading.
    calls_before = len(calls)
    with pytest.raises(ValueError, match="Specify exactly one"):
        await bot.send_file(b"data", group_id="cid1", user_ids=["staff1"])
    with pytest.raises(ValueError, match="Specify exactly one"):
        await bot.send_image(b"img", group_id="cid1", user_ids=["staff1"])
    assert len(calls) == calls_before


@pytest.mark.anyio
async def test_streaming_download_and_size_guards(
    driver_factory, monkeypatch, tmp_path
):
    driver = driver_factory([])
    bot = Bot(Adapter(driver), BotInfo(client_id="bot", client_secret="test"))

    async def request(setup):
        if setup.url.path == "/v1.0/oauth2/accessToken":
            return Response(200, content=b'{"accessToken":"tok","expireIn":7200}')
        if setup.url.path == "/v1.0/robot/messageFiles/download":
            assert setup.json == {"downloadCode": "code1", "robotCode": "bot"}
            return Response(
                200,
                content=b'{"downloadUrl":"https://dl.dingtalk.com/file.bin"}',
            )
        raise AssertionError(f"Unexpected URL {setup.url}")

    async def stream_request(setup, *, chunk_size=1024):
        assert str(setup.url) == "https://dl.dingtalk.com/file.bin"
        yield Response(200, headers={"content-length": "10"}, content=b"hello")
        yield Response(200, headers={"content-length": "10"}, content=b"world")

    monkeypatch.setattr(driver, "request", request)
    monkeypatch.setattr(driver, "stream_request", stream_request)

    # 1. Successful bounded memory download.
    data = await bot.download_file("code1", max_bytes=20)
    assert data == b"helloworld"

    # 2. Content-Length pre-check rejects oversized file immediately.
    with pytest.raises(ValueError, match="exceeds max_bytes"):
        await bot.download_file("code1", max_bytes=5)

    # 3. Attachment.size pre-check rejects before calling API.
    oversized_seg = File(download_code="code1", name="big.bin", size=100)
    with pytest.raises(ValueError, match="exceeds max_bytes"):
        await bot.download_file(oversized_seg, max_bytes=50)

    # 4. Streaming download to disk writes atomically and cleans up on overflow.
    dest = tmp_path / "saved.bin"
    written = await bot.download_file_to("code1", dest, max_bytes=20)
    assert written == 10
    assert dest.read_bytes() == b"helloworld"

    dest_fail = tmp_path / "fail.bin"
    with pytest.raises(ValueError, match="exceeds max_bytes"):
        await bot.download_file_to("code1", dest_fail, max_bytes=5)
    assert not dest_fail.exists()
    assert list(tmp_path.glob("*.part")) == []


@pytest.mark.anyio
async def test_download_allows_http_presigned_url_and_rejects_unsafe_urls(
    driver_factory, monkeypatch
):
    from nonebot.adapters.dingtalk.exception import StreamProtocolError

    driver = driver_factory([])
    bot = Bot(Adapter(driver), BotInfo(client_id="bot", client_secret="test"))
    presigned = "http://static.dingtalk.com/file.pdf?Expires=123&Signature=abc%2Fdef%3D"
    returned_url = f"  {presigned}  "

    async def request(setup):
        if setup.url.path == "/v1.0/oauth2/accessToken":
            return Response(200, content=b'{"accessToken":"tok","expireIn":7200}')
        if setup.url.path == "/v1.0/robot/messageFiles/download":
            payload = json.dumps({"downloadUrl": returned_url}).encode()
            return Response(200, content=payload)
        raise AssertionError(f"Unexpected URL {setup.url}")

    seen_urls: list[str] = []

    async def stream_request(setup, *, chunk_size=1024):
        seen_urls.append(str(setup.url))
        yield Response(200, headers={"content-length": "3"}, content=b"pdf")

    monkeypatch.setattr(driver, "request", request)
    monkeypatch.setattr(driver, "stream_request", stream_request)

    data = await bot.download_file("code-http", max_bytes=20)
    assert data == b"pdf"
    assert seen_urls == [presigned]

    for bad_url in ("file:///etc/passwd", "https://user:pass@dl.dingtalk.com/a.bin"):
        returned_url = bad_url
        with pytest.raises(StreamProtocolError, match="Invalid DingTalk download URL"):
            await bot.download_file("code-bad", max_bytes=20)


@pytest.mark.anyio
async def test_builtin_scene_permissions(driver_factory):
    driver = driver_factory([])
    bot = Bot(Adapter(driver), BotInfo(client_id="bot", client_secret="test"))
    ev_priv = _make_private_event()
    ev_grp = _make_group_event(is_admin=False)
    ev_admin = _make_group_event(is_admin=True)

    assert await PRIVATE(bot, ev_priv) is True
    assert await PRIVATE(bot, ev_grp) is False
    assert await GROUP(bot, ev_grp) is True
    assert await GROUP(bot, ev_priv) is False
    assert await GROUP_ADMIN(bot, ev_admin) is True
    assert await GROUP_ADMIN(bot, ev_grp) is False
