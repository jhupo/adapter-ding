"""Media uploads and bounded streaming downloads."""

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

from .exception import DingTalkProtocolError, NetworkFailure
from .internal.endpoints._base import parse_errcode_receipt, request_json, require_text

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
        raise DingTalkProtocolError(f"Invalid DingTalk {label} URL (scheme={url.scheme!r}, host={url.host!r}).")
    return url


def _check_content_length(raw_len: str | None, max_bytes: int) -> None:
    if not max_bytes or raw_len is None:
        return
    try:
        declared = int(raw_len)
    except (TypeError, ValueError):
        return
    if declared > max_bytes:
        raise ValueError(f"DingTalk file size ({declared} bytes) exceeds max_bytes ({max_bytes}).")


def _upload_limit(media_type: MediaType) -> int:
    if media_type not in MEDIA_UPLOAD_LIMITS:
        raise ValueError(f"Unsupported DingTalk media type: {media_type}")
    return MEDIA_UPLOAD_LIMITS[media_type]


async def read_upload_file(path: Path, media_type: MediaType) -> bytes:
    limit = _upload_limit(media_type)
    async with await anyio.open_file(path, "rb") as file:
        data = await file.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"DingTalk {media_type} upload exceeds limit ({limit} bytes).")
    return data


async def upload_media(
    adapter: "Adapter",
    token: str,
    data: bytes,
    filename: str,
    *,
    media_type: MediaType = "file",
    content_type: str | None = None,
) -> str:
    """Upload media and return its ID."""
    limit = _upload_limit(media_type)
    clean_name = Path(filename).name.strip()
    if not clean_name:
        raise ValueError("Filename must be a non-empty file name.")
    if not data:
        raise ValueError("Cannot upload an empty media payload.")
    if len(data) > limit:
        raise ValueError(f"DingTalk {media_type} upload exceeds limit ({len(data)} bytes > {limit} bytes).")

    mime = content_type or mimetypes.guess_type(clean_name)[0] or "application/octet-stream"
    url = URL("https://oapi.dingtalk.com/media/upload").with_query({"access_token": token, "type": media_type})
    response = await adapter.request(
        Request(
            "POST",
            url,
            files={"media": (clean_name, data, mime)},
            timeout=MEDIA_TIMEOUT,
        )
    )
    receipt = parse_errcode_receipt(response, label="media upload")
    return require_text(receipt, "media_id", "media upload")


async def get_file_download_url(
    adapter: "Adapter",
    robot_code: str,
    token: str,
    download_code: str,
) -> str:
    """Exchange a download code for a temporary URL."""
    code = download_code.strip()
    if not code:
        raise ValueError("download_code must be a non-empty string.")
    receipt = await request_json(
        adapter,
        "/v1.0/robot/messageFiles/download",
        {"downloadCode": code, "robotCode": robot_code},
        token=token,
    )
    cleaned = require_text(receipt, "downloadUrl", "file download").strip()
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
    received_response = False
    async for response in adapter.driver.stream_request(setup, chunk_size=chunk_size):
        if not 200 <= response.status_code < 300:
            raise NetworkFailure(f"DingTalk file download failed (HTTP {response.status_code}).")
        if not received_response:
            received_response = True
            _check_content_length(response.headers.get("content-length"), max_bytes)
            if headers_out is not None and (disposition := response.headers.get("content-disposition")):
                headers_out["content-disposition"] = disposition
        chunk = response.content or b""
        if isinstance(chunk, str):
            chunk = chunk.encode("utf-8")
        if max_bytes > 0 and received + len(chunk) > max_bytes:
            raise ValueError(f"DingTalk file download exceeded max_bytes ({max_bytes}).")
        received += len(chunk)
        if chunk:
            yield chunk
    if not received_response:
        raise NetworkFailure("DingTalk file download returned no HTTP response chunks.")


async def download_bytes(
    adapter: "Adapter",
    download_url: str,
    *,
    max_bytes: int,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
) -> bytes:
    """Collect a streamed download in memory, enforcing the byte limit."""
    buf = bytearray()
    async for chunk in _iter_download_chunks(adapter, download_url, max_bytes=max_bytes, chunk_size=chunk_size):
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
    """Stream to a temporary file and infer the suffix for .file destinations."""
    await anyio.Path(dest.parent).mkdir(parents=True, exist_ok=True)
    temporary_path = dest.parent / f".{dest.name}.{uuid4().hex}.part"
    headers: dict[str, str] = {}
    written = 0
    try:
        async with await anyio.open_file(temporary_path, "wb") as file:
            async for chunk in _iter_download_chunks(
                adapter,
                download_url,
                max_bytes=max_bytes,
                chunk_size=chunk_size,
                headers_out=headers,
            ):
                await file.write(chunk)
                written += len(chunk)
        target = dest
        if dest.suffix == ".file":
            suffix = _resolve_suffix(filename, headers.get("content-disposition"))
            if suffix:
                target = dest.with_suffix(suffix)
        await anyio.to_thread.run_sync(temporary_path.replace, target)
        return written
    except BaseException:
        with anyio.CancelScope(shield=True):
            await anyio.Path(temporary_path).unlink(missing_ok=True)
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
