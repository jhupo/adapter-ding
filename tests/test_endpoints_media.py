"""媒体接口处理器：上传限流、token 回退、下载限流与落盘扩展名。"""

from pathlib import Path

from conftest import json_response
from nonebot.drivers import Response
import pytest

from nonebot.adapters.dingtalk.exception import (
    NetworkFailure,
    ReplyRejected,
    StreamProtocolError,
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
    _adapter, bot, calls, _queue = api_factory(
        [json_response(body={"errcode": 0, "media_id": "media-1"})]
    )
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
        await bot.upload_media(
            b"x" * (MEDIA_UPLOAD_LIMITS["voice"] + 1), "a.mp3", media_type="voice"
        )
    with pytest.raises(TypeError, match="bytes or Path"):
        await bot.upload_media("media-id", "a.txt")


@pytest.mark.anyio
async def test_upload_media_falls_back_to_legacy_token(api_factory) -> None:
    _adapter, bot, calls, _queue = api_factory(
        [
            json_response(body={"errcode": 40001, "errmsg": "invalid token"}),
            json_response(
                body={"errcode": 0, "access_token": "legacy", "expires_in": 7200}
            ),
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
    _adapter, bot, _calls, _queue = api_factory(
        [json_response(body={"errcode": 40008, "errmsg": "bad param"})]
    )
    with pytest.raises(ReplyRejected) as exc_info:
        await bot.upload_media(b"data", "a.txt")
    assert exc_info.value.code == 40008


@pytest.mark.anyio
async def test_get_file_url_and_download_code_validation(api_factory) -> None:
    _adapter, bot, calls, _queue = api_factory(
        [json_response(body={"downloadUrl": "https://files.dingtalk.com/x?sig=1"})]
    )
    url = await bot.get_file_url("code-1")
    assert url == "https://files.dingtalk.com/x?sig=1"
    assert calls[0].url.path == "/v1.0/robot/messageFiles/download"
    assert calls[0].json == {"downloadCode": "code-1", "robotCode": "bot"}

    with pytest.raises(ValueError, match="download_code"):
        await bot.get_file_url("  ")

    _adapter, bot, _calls, _queue = api_factory([json_response(body={})])
    with pytest.raises(StreamProtocolError, match="downloadUrl"):
        await bot.get_file_url("code-1")

    _adapter, bot, _calls, _queue = api_factory(
        [json_response(body={"downloadUrl": "file:///etc/passwd"})]
    )
    with pytest.raises(StreamProtocolError, match="Invalid DingTalk download URL"):
        await bot.get_file_url("code-1")


@pytest.mark.anyio
async def test_download_file_guards_size(api_factory, monkeypatch) -> None:
    adapter, bot, _calls, _queue = api_factory(
        [json_response(body={"downloadUrl": "https://files.dingtalk.com/x"})]
    )
    _patch_stream(monkeypatch, adapter.driver, [(200, b"abc", None)])
    assert await bot.download_file("code", max_bytes=10) == b"abc"

    adapter, bot, _calls, _queue = api_factory(
        [json_response(body={"downloadUrl": "https://files.dingtalk.com/x"})]
    )
    _patch_stream(
        monkeypatch,
        adapter.driver,
        [(200, b"", {"content-length": "999"})],
    )
    with pytest.raises(ValueError, match="exceeds max_bytes"):
        await bot.download_file("code", max_bytes=10)

    adapter, bot, _calls, _queue = api_factory(
        [json_response(body={"downloadUrl": "https://files.dingtalk.com/x"})]
    )
    _patch_stream(monkeypatch, adapter.driver, [(200, b"0123456789", None)])
    with pytest.raises(ValueError, match="exceeded max_bytes"):
        await bot.download_file("code", max_bytes=4)

    adapter, bot, _calls, _queue = api_factory(
        [json_response(body={"downloadUrl": "https://files.dingtalk.com/x"})]
    )
    _patch_stream(monkeypatch, adapter.driver, [(403, b"", None)])
    with pytest.raises(NetworkFailure, match="HTTP 403"):
        await bot.download_file("code")


@pytest.mark.anyio
async def test_download_file_to_fixes_dot_file_extension(
    api_factory, monkeypatch, tmp_path
) -> None:
    adapter, bot, _calls, _queue = api_factory(
        [json_response(body={"downloadUrl": "https://files.dingtalk.com/x"})]
    )
    _patch_stream(
        monkeypatch,
        adapter.driver,
        [(200, b"hello", {"content-disposition": 'attachment; filename="报告.pdf"'})],
    )
    written = await bot.download_file_to("code", tmp_path / "dl.file")
    assert written == 5
    assert (tmp_path / "dl.pdf").read_bytes() == b"hello"
    assert not (tmp_path / "dl.file").exists()
    assert list(tmp_path.iterdir()) == [tmp_path / "dl.pdf"]


@pytest.mark.anyio
async def test_download_file_to_keeps_explicit_filename(
    api_factory, monkeypatch, tmp_path
) -> None:
    adapter, bot, _calls, _queue = api_factory(
        [json_response(body={"downloadUrl": "https://files.dingtalk.com/x"})]
    )
    _patch_stream(monkeypatch, adapter.driver, [(200, b"hi", None)])
    await bot.download_file_to("code", tmp_path / "out.file", filename="data.xlsx")
    assert (tmp_path / "out.xlsx").read_bytes() == b"hi"


@pytest.mark.anyio
async def test_download_file_to_cleans_partial_file_on_error(
    api_factory, monkeypatch, tmp_path
) -> None:
    adapter, bot, _calls, _queue = api_factory(
        [json_response(body={"downloadUrl": "https://files.dingtalk.com/x"})]
    )
    _patch_stream(monkeypatch, adapter.driver, [(500, b"boom", None)])
    dest = tmp_path / "out.bin"
    with pytest.raises(NetworkFailure):
        await bot.download_file_to("code", dest)
    assert list(tmp_path.iterdir()) == []
    assert not Path(dest).exists()
