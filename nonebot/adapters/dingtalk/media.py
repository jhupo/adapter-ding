"""媒体上传与受限流式下载的纯函数实现。"""

from collections.abc import AsyncIterator
import mimetypes
from pathlib import Path
import re
from typing import TYPE_CHECKING, Literal
from urllib.parse import unquote
from uuid import uuid4

import anyio
from nonebot.drivers import HTTPClientMixin, Request, Timeout
from yarl import URL

from .exception import NetworkFailure, StreamProtocolError
from .internal.endpoints._base import parse_errcode_receipt, request_json

if TYPE_CHECKING:
    from .adapter import Adapter

MediaType = Literal["file", "image", "voice", "video"]

MEDIA_UPLOAD_LIMITS: dict[MediaType, int] = {
    "file": 20 * 1024 * 1024,
    "image": 20 * 1024 * 1024,
    "voice": 2 * 1024 * 1024,
    "video": 20 * 1024 * 1024,
}
DEFAULT_CHUNK_SIZE = 65536
MEDIA_TIMEOUT = 60.0
TOKEN_EXPIRED_ERRCODES = frozenset({40001, 40014})
_DISPOSITION_FILENAME = re.compile(r"filename\*?=(?:UTF-8'')?\"?([^\";]+)", re.I)


def _validate_download_url(raw_url: str, label: str) -> URL:
    cleaned = raw_url.strip()
    try:
        url = URL(cleaned, encoded=True)
    except ValueError:
        url = URL(cleaned)
    if url.scheme not in ("https", "http") or not url.host or url.user is not None:
        raise StreamProtocolError(
            f"Invalid DingTalk {label} URL (scheme={url.scheme!r}, host={url.host!r})."
        )
    return url


def _check_content_length(headers: object, max_bytes: int) -> None:
    if max_bytes <= 0 or not hasattr(headers, "get"):
        return
    raw_len = headers.get("content-length") or headers.get("Content-Length")  # type: ignore[union-attr]
    if raw_len is None:
        return
    try:
        declared = int(raw_len)
    except (TypeError, ValueError):
        return
    if declared > max_bytes:
        raise ValueError(
            f"DingTalk file size ({declared} bytes) exceeds max_bytes ({max_bytes})."
        )


async def upload_media(
    adapter: "Adapter",
    token: str,
    data: bytes,
    filename: str,
    *,
    media_type: MediaType = "file",
    content_type: str | None = None,
) -> str:
    """上传媒体并返回 media_id。"""
    if media_type not in MEDIA_UPLOAD_LIMITS:
        raise ValueError(f"Unsupported DingTalk media type: {media_type}")
    clean_name = Path(filename).name.strip()
    if not clean_name:
        raise ValueError("Filename must be a non-empty file name.")
    if not data:
        raise ValueError("Cannot upload an empty media payload.")
    limit = MEDIA_UPLOAD_LIMITS[media_type]
    if len(data) > limit:
        raise ValueError(
            f"DingTalk {media_type} upload exceeds limit "
            f"({len(data)} bytes > {limit} bytes)."
        )

    mime = (
        content_type
        or mimetypes.guess_type(clean_name)[0]
        or "application/octet-stream"
    )
    url = URL("https://oapi.dingtalk.com/media/upload").with_query(
        {"access_token": token, "type": media_type}
    )
    response = await adapter.request(
        Request(
            "POST",
            url,
            files={"media": (clean_name, data, mime)},
            timeout=MEDIA_TIMEOUT,
        )
    )
    receipt = parse_errcode_receipt(response, label="media upload")
    media_id = receipt.get("media_id")
    if not isinstance(media_id, str) or not media_id.strip():
        raise StreamProtocolError("DingTalk media upload receipt has no media_id.")
    return media_id


async def get_file_download_url(
    adapter: "Adapter",
    robot_code: str,
    token: str,
    download_code: str,
) -> str:
    """把消息里的 downloadCode 换成临时 downloadUrl。"""
    code = download_code.strip()
    if not code:
        raise ValueError("download_code must be a non-empty string.")
    receipt = await request_json(
        adapter,
        "/v1.0/robot/messageFiles/download",
        {"downloadCode": code, "robotCode": robot_code},
        token=token,
    )
    raw_url = receipt.get("downloadUrl")
    if not isinstance(raw_url, str) or not raw_url.strip():
        raise StreamProtocolError("DingTalk file download receipt has no downloadUrl.")
    cleaned = raw_url.strip()
    _validate_download_url(cleaned, "download")
    return cleaned


async def _iter_download_chunks(
    adapter: "Adapter",
    download_url: str,
    *,
    max_bytes: int,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    headers_out: dict[str, str] | None = None,
) -> AsyncIterator[bytes]:
    url = _validate_download_url(download_url, "download")
    if not isinstance(adapter.driver, HTTPClientMixin):
        raise TypeError("Driver does not support HTTPClientMixin.")
    timeout = Timeout(total=None, connect=30.0, read=MEDIA_TIMEOUT)
    setup = Request("GET", url, timeout=timeout)
    received = 0
    async for resp in adapter.driver.stream_request(setup, chunk_size=chunk_size):
        if not 200 <= resp.status_code < 300:
            raise NetworkFailure(
                f"DingTalk file download failed (HTTP {resp.status_code})."
            )
        if headers_out is not None and not headers_out:
            headers_out.update({k.lower(): v for k, v in dict(resp.headers).items()})
        _check_content_length(resp.headers, max_bytes)
        chunk = resp.content or b""
        if isinstance(chunk, str):
            chunk = chunk.encode("utf-8")
        if max_bytes > 0 and received + len(chunk) > max_bytes:
            raise ValueError(
                f"DingTalk file download exceeded max_bytes ({max_bytes})."
            )
        received += len(chunk)
        if chunk:
            yield chunk


async def download_bytes(
    adapter: "Adapter",
    download_url: str,
    *,
    max_bytes: int,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
) -> bytes:
    """把钉钉文件流式下载到内存，max_bytes 双重保护。"""
    buf = bytearray()
    async for chunk in _iter_download_chunks(
        adapter, download_url, max_bytes=max_bytes, chunk_size=chunk_size
    ):
        buf.extend(chunk)
    return bytes(buf)


def _resolve_suffix(filename: str | None, disposition: str | None) -> str | None:
    if filename:
        suffix = Path(filename).suffix
        if suffix:
            return suffix
    if disposition:
        matched = _DISPOSITION_FILENAME.search(disposition)
        if matched:
            suffix = Path(unquote(matched.group(1).strip())).suffix
            if suffix:
                return suffix
    return None


async def download_to_path(
    adapter: "Adapter",
    download_url: str,
    dest: Path,
    *,
    max_bytes: int,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    filename: str | None = None,
) -> int:
    """把钉钉文件流式落盘（O(1) 内存），`.file` 落地名按来源修正扩展名。"""
    await anyio.Path(dest.parent).mkdir(parents=True, exist_ok=True)
    tmp_path = dest.parent / f".{dest.name}.{uuid4().hex}.part"
    headers: dict[str, str] = {}
    written = 0
    try:
        async with await anyio.open_file(tmp_path, "wb") as fh:
            async for chunk in _iter_download_chunks(
                adapter,
                download_url,
                max_bytes=max_bytes,
                chunk_size=chunk_size,
                headers_out=headers,
            ):
                await fh.write(chunk)
                written += len(chunk)
        target = dest
        if dest.suffix == ".file":
            suffix = _resolve_suffix(filename, headers.get("content-disposition"))
            if suffix:
                target = dest.with_suffix(suffix)
        await anyio.to_thread.run_sync(tmp_path.replace, target)
        return written
    except BaseException:
        await anyio.Path(tmp_path).unlink(missing_ok=True)
        raise


__all__ = [
    "DEFAULT_CHUNK_SIZE",
    "MEDIA_TIMEOUT",
    "MEDIA_UPLOAD_LIMITS",
    "TOKEN_EXPIRED_ERRCODES",
    "MediaType",
    "download_bytes",
    "download_to_path",
    "get_file_download_url",
    "upload_media",
]
