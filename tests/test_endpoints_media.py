"""Tests for endpoints media."""

from pathlib import Path

from conftest import json_response
from nonebot.drivers import Response
import pytest

from nonebot.adapters.dingtalk.exception import (
    DingTalkProtocolError,
    LegacyApiRejected,
    NetworkFailure,
)
from nonebot.adapters.dingtalk.media import MEDIA_UPLOAD_LIMITS


def _patch_stream(monkeypatch, driver, batches):
    """batches: list[(status, chunk_bytes, headers)]"""

    async def stream_request(setup, *, chunk_size: int = 1024):
        for status, content, headers in batches:
            yield Response(status, content=content, headers=headers or {})

    monkeypatch.setattr(driver, "stream_request", stream_request)


@pytest.mark.anyio
async def test_upload_media_limits_and_receipt(api_factory) -> None:
    _adapter, bot, calls, _queue = api_factory([json_response(body={"errcode": 0, "media_id": "media-1"})])
    assert await bot.upload_media(b"data", "a.txt", media_type="file") == "media-1"
    assert calls[0].url.host == "oapi.dingtalk.com"
    assert calls[0].url.path == "/media/upload"
    assert calls[0].url.query.get("type") == "file"
    assert calls[0].url.query.get("access_token") == "token"

    with pytest.raises(ValueError, match="empty"):
        await bot.upload_media(b"", "a.txt")
    with pytest.raises(ValueError, match="non-empty file name"):
        await bot.upload_media(b"x", "   ")
    with pytest.raises(ValueError, match="exceeds limit"):
        await bot.upload_media(b"x" * (MEDIA_UPLOAD_LIMITS["voice"] + 1), "a.mp3", media_type="voice")
    with pytest.raises(TypeError, match="bytes or Path"):
        await bot.upload_media("media-id", "a.txt")


@pytest.mark.anyio
async def test_upload_media_falls_back_to_legacy_token(api_factory) -> None:
    _adapter, bot, calls, _queue = api_factory(
        [
            json_response(body={"errcode": 40001, "errmsg": "invalid token"}),
            json_response(body={"errcode": 0, "access_token": "legacy", "expires_in": 7200}),
            json_response(body={"errcode": 0, "media_id": "media-2"}),
        ]
    )
    assert await bot.upload_media(b"data", "a.txt") == "media-2"
    assert [call.url.path for call in calls] == [
        "/media/upload",
        "/gettoken",
        "/media/upload",
    ]
    assert calls[1].url.query.get("appkey") == "bot"
    assert calls[2].url.query.get("access_token") == "legacy"


@pytest.mark.anyio
async def test_upload_media_propagates_other_errcodes(api_factory) -> None:
    _adapter, bot, _calls, _queue = api_factory([json_response(body={"errcode": 40008, "errmsg": "bad param"})])
    with pytest.raises(LegacyApiRejected) as exc_info:
        await bot.upload_media(b"data", "a.txt")
    assert exc_info.value.code == 40008


@pytest.mark.anyio
async def test_get_file_url_and_download_code_validation(api_factory) -> None:
    _adapter, bot, calls, _queue = api_factory(
        [json_response(body={"downloadUrl": "https://files.dingtalk.com/x?sig=1"})]
    )
    url = await bot.get_file_download_url("code-1")
    assert url == "https://files.dingtalk.com/x?sig=1"
    assert calls[0].url.path == "/v1.0/robot/messageFiles/download"
    assert calls[0].json == {"downloadCode": "code-1", "robotCode": "bot"}

    with pytest.raises(ValueError, match="download_code"):
        await bot.get_file_download_url("  ")

    _adapter, bot, _calls, _queue = api_factory([json_response(body={})])
    with pytest.raises(DingTalkProtocolError, match="downloadUrl"):
        await bot.get_file_download_url("code-1")

    _adapter, bot, _calls, _queue = api_factory([json_response(body={"downloadUrl": "file:///etc/passwd"})])
    with pytest.raises(DingTalkProtocolError, match="Invalid DingTalk download URL"):
        await bot.get_file_download_url("code-1")


@pytest.mark.anyio
async def test_download_file_guards_size(api_factory, monkeypatch) -> None:
    adapter, bot, _calls, _queue = api_factory([json_response(body={"downloadUrl": "https://files.dingtalk.com/x"})])
    _patch_stream(monkeypatch, adapter.driver, [(200, b"abc", None)])
    assert await bot.download_file("code", max_bytes=10) == b"abc"

    adapter, bot, _calls, _queue = api_factory([json_response(body={"downloadUrl": "https://files.dingtalk.com/x"})])
    _patch_stream(
        monkeypatch,
        adapter.driver,
        [(200, b"", {"content-length": "999"})],
    )
    with pytest.raises(ValueError, match="exceeds max_bytes"):
        await bot.download_file("code", max_bytes=10)

    adapter, bot, _calls, _queue = api_factory([json_response(body={"downloadUrl": "https://files.dingtalk.com/x"})])
    _patch_stream(monkeypatch, adapter.driver, [(200, b"0123456789", None)])
    with pytest.raises(ValueError, match="exceeded max_bytes"):
        await bot.download_file("code", max_bytes=4)

    adapter, bot, _calls, _queue = api_factory([json_response(body={"downloadUrl": "https://files.dingtalk.com/x"})])
    _patch_stream(monkeypatch, adapter.driver, [(403, b"", None)])
    with pytest.raises(NetworkFailure, match="HTTP 403"):
        await bot.download_file("code")


@pytest.mark.anyio
async def test_download_file_to_fixes_dot_file_extension(api_factory, monkeypatch, tmp_path) -> None:
    adapter, bot, _calls, _queue = api_factory([json_response(body={"downloadUrl": "https://files.dingtalk.com/x"})])
    _patch_stream(
        monkeypatch,
        adapter.driver,
        [(200, b"hello", {"content-disposition": 'attachment; filename="报告.pdf"'})],
    )
    written = await bot.download_file_to_path("code", tmp_path / "dl.file")
    assert written == 5
    assert (tmp_path / "dl.pdf").read_bytes() == b"hello"
    assert not (tmp_path / "dl.file").exists()
    assert list(tmp_path.iterdir()) == [tmp_path / "dl.pdf"]


@pytest.mark.anyio
async def test_download_file_to_keeps_explicit_filename(api_factory, monkeypatch, tmp_path) -> None:
    adapter, bot, _calls, _queue = api_factory([json_response(body={"downloadUrl": "https://files.dingtalk.com/x"})])
    _patch_stream(monkeypatch, adapter.driver, [(200, b"hi", None)])
    await bot.download_file_to_path("code", tmp_path / "out.file", filename="data.xlsx")
    assert (tmp_path / "out.xlsx").read_bytes() == b"hi"


@pytest.mark.anyio
async def test_download_file_to_cleans_partial_file_on_error(api_factory, monkeypatch, tmp_path) -> None:
    adapter, bot, _calls, _queue = api_factory([json_response(body={"downloadUrl": "https://files.dingtalk.com/x"})])
    _patch_stream(monkeypatch, adapter.driver, [(500, b"boom", None)])
    dest = tmp_path / "out.bin"
    with pytest.raises(NetworkFailure):
        await bot.download_file_to_path("code", dest)
    assert list(tmp_path.iterdir()) == []
    assert not Path(dest).exists()


@pytest.mark.anyio
async def test_zero_chunks_preserve_existing_file(api_factory, monkeypatch, tmp_path):
    adapter, bot, _, _ = api_factory([json_response(body={"downloadUrl": "https://example.test/file"})] * 4)
    dest = tmp_path / "saved.bin"
    dest.write_bytes(b"previous")
    _patch_stream(monkeypatch, adapter.driver, [])
    with pytest.raises(NetworkFailure, match="no HTTP response"):
        await bot.download_file("code")
    with pytest.raises(NetworkFailure, match="no HTTP response"):
        await bot.download_file_to_path("code", dest)
    assert dest.read_bytes() == b"previous"
    assert list(tmp_path.iterdir()) == [dest]
    _patch_stream(monkeypatch, adapter.driver, [(200, b"", None)])
    assert await bot.download_file("code") == b""
    _patch_stream(monkeypatch, adapter.driver, [(200, b"a", {"CONTENT-LENGTH": "2"}), (200, b"b", None)])
    assert await bot.download_file("code", max_bytes=2) == b"ab"


@pytest.mark.anyio
async def test_cancelled_download_cleans_partial_file(api_factory, monkeypatch, tmp_path):
    import anyio

    adapter, bot, _, _ = api_factory([json_response(body={"downloadUrl": "https://example.test/file"})])
    dest = tmp_path / "saved.bin"
    dest.write_bytes(b"previous")

    async def stream(*args, **kwargs):
        yield Response(200, content=b"partial")
        scope.cancel()
        await anyio.lowlevel.checkpoint()

    monkeypatch.setattr(adapter.driver, "stream_request", stream)
    with anyio.CancelScope() as scope:
        await bot.download_file_to_path("code", dest)
    assert scope.cancelled_caught
    assert dest.read_bytes() == b"previous"
    assert list(tmp_path.iterdir()) == [dest]


@pytest.mark.anyio
@pytest.mark.parametrize("options", [{"max_bytes": -1}, {"chunk_size": 0}, {"chunk_size": -1}])
async def test_download_limits_checked_before_url_lookup(api_factory, tmp_path, options):
    _, bot, calls, _ = api_factory([])
    with pytest.raises(ValueError, match=r"max_bytes|chunk_size"):
        await bot.download_file("code", **options)
    with pytest.raises(ValueError, match=r"max_bytes|chunk_size"):
        await bot.call_api("download_file_to_path", download_code="code", dest=tmp_path / "file", **options)
    assert not calls


@pytest.mark.anyio
async def test_path_upload_is_bounded(api_factory, tmp_path, monkeypatch):
    import anyio

    monkeypatch.setitem(MEDIA_UPLOAD_LIMITS, "file", 4)
    path = tmp_path / "input.txt"
    _, bot, calls, _ = api_factory([json_response(body={"errcode": 0, "media_id": "id"})])
    sizes = []
    read = anyio.AsyncFile.read

    async def record_read(file, size=-1):
        sizes.append(size)
        return await read(file, size)

    monkeypatch.setattr(anyio.AsyncFile, "read", record_read)
    path.write_bytes(b"1234")
    assert await bot.upload_media(path) == "id"
    path.write_bytes(b"123456789")
    with pytest.raises(ValueError, match="exceeds limit"):
        await bot.upload_media(path)
    assert sizes == [5, 5]
    assert len(calls) == 1


@pytest.mark.anyio
async def test_file_metadata_and_audio_video_delivery(api_factory, tmp_path):
    import json

    from nonebot.adapters.dingtalk.message import Audio, File, Video

    path = tmp_path / "source.txt"
    path.write_bytes(b"file")
    segment = File(path, name="report.csv")
    assert segment.data["file_type"] == "csv"
    assert File(b"file", name="a.txt", file_type="raw").data["file_type"] == "raw"
    assert File("id").data["file_type"] == "bin"
    _, bot, calls, _ = api_factory(
        [json_response(body={"errcode": 0, "media_id": "id"}), *[json_response(body={"processQueryKey": "q"})] * 3]
    )
    await bot.send_group_message("g", segment)
    assert json.loads(calls[1].json["msgParam"])["fileType"] == segment.data["file_type"]
    await bot.send_private_message(("user",), Audio("audio-id", duration=2))
    await bot.send_group_message("g", Video("video-id", duration=3, cover="cover-id"))
    assert calls[2].json["msgKey"] == "sampleAudio"
    assert calls[2].json["userIds"] == ["user"]
    assert json.loads(calls[2].json["msgParam"]) == {"mediaId": "audio-id", "duration": "2"}
    assert calls[3].json["msgKey"] == "sampleVideo"
    assert json.loads(calls[3].json["msgParam"])["picMediaId"] == "cover-id"


@pytest.mark.anyio
async def test_attachment_limits_before_download(api_factory, tmp_path):
    from nonebot.adapters.dingtalk.message import File

    adapter, bot, calls, _ = api_factory([])
    adapter.dingtalk_config.dingtalk_max_download_bytes = 3
    attachment = File(download_code="dc", size=4)
    with pytest.raises(ValueError, match="exceeds max_bytes"):
        await bot.download_file(attachment)
    with pytest.raises(ValueError, match="exceeds max_bytes"):
        await bot.download_file_to_path(attachment, tmp_path / "out", max_bytes=3)
    with pytest.raises(ValueError, match="download_code"):
        await bot.get_file_download_url(File(b"file"))
    assert not calls
