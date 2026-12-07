"""Media upload and bounded streaming file download helpers for DingTalk."""

import json
import mimetypes
from pathlib import Path
from typing import TYPE_CHECKING, Literal
from uuid import uuid4

from nonebot.drivers import HTTPClientMixin, Request, Timeout
from yarl import URL

from .exception import NetworkFailure, ReplyRejected, StreamProtocolError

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
    """Upload a media payload to DingTalk and return its media_id."""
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
    if not 200 <= response.status_code < 300:
        raise NetworkFailure(
            f"DingTalk media upload failed (HTTP {response.status_code})."
        )
    try:
        receipt = json.loads(response.content or b"null")
    except (UnicodeDecodeError, ValueError) as exc:
        raise StreamProtocolError("Invalid DingTalk media upload receipt.") from exc
    if not isinstance(receipt, dict) or "errcode" not in receipt:
        raise StreamProtocolError("Invalid DingTalk media upload receipt.")
    if receipt["errcode"] != 0:
        raise ReplyRejected(int(receipt["errcode"]))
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
    """Exchange a robot message downloadCode for a temporary downloadUrl."""
    code = download_code.strip()
    if not code:
        raise ValueError("download_code must be a non-empty string.")
    receipt = await adapter.request_json(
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


async def download_bytes(
    adapter: "Adapter",
    download_url: str,
    *,
    max_bytes: int,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
) -> bytes:
    """Stream-download a DingTalk file into memory with strict max_bytes protection."""
    url = _validate_download_url(download_url, "download")
    if not isinstance(adapter.driver, HTTPClientMixin):
        raise TypeError("Driver does not support HTTPClientMixin.")
    timeout = Timeout(total=None, connect=30.0, read=MEDIA_TIMEOUT)
    setup = Request("GET", url, timeout=timeout)
    buf = bytearray()
    async for resp in adapter.driver.stream_request(setup, chunk_size=chunk_size):
        if not 200 <= resp.status_code < 300:
            raise NetworkFailure(
                f"DingTalk file download failed (HTTP {resp.status_code})."
            )
        _check_content_length(resp.headers, max_bytes)
        chunk = resp.content or b""
        if isinstance(chunk, str):
            chunk = chunk.encode("utf-8")
        if max_bytes > 0 and len(buf) + len(chunk) > max_bytes:
            raise ValueError(
                f"DingTalk file download exceeded max_bytes ({max_bytes})."
            )
        buf.extend(chunk)
    return bytes(buf)


async def download_to_path(
    adapter: "Adapter",
    download_url: str,
    dest: Path,
    *,
    max_bytes: int,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
) -> int:
    """Stream-download a DingTalk file directly to disk with O(1) memory usage."""
    url = _validate_download_url(download_url, "download")
    if not isinstance(adapter.driver, HTTPClientMixin):
        raise TypeError("Driver does not support HTTPClientMixin.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest.parent / f".{dest.name}.{uuid4().hex}.part"
    timeout = Timeout(total=None, connect=30.0, read=MEDIA_TIMEOUT)
    setup = Request("GET", url, timeout=timeout)
    written = 0
    try:
        with tmp_path.open("wb") as fh:
            async for resp in adapter.driver.stream_request(
                setup, chunk_size=chunk_size
            ):
                if not 200 <= resp.status_code < 300:
                    raise NetworkFailure(
                        f"DingTalk file download failed (HTTP {resp.status_code})."
                    )
                _check_content_length(resp.headers, max_bytes)
                chunk = resp.content or b""
                if isinstance(chunk, str):
                    chunk = chunk.encode("utf-8")
                if max_bytes > 0 and written + len(chunk) > max_bytes:
                    raise ValueError(
                        f"DingTalk file download exceeded max_bytes ({max_bytes})."
                    )
                if chunk:
                    fh.write(chunk)
                    written += len(chunk)
        tmp_path.replace(dest)
        return written
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise
