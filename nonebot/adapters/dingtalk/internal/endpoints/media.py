"""Media upload and download endpoints."""

from pathlib import Path
from typing import TYPE_CHECKING, Any

from nonebot.adapters.dingtalk import media
from nonebot.adapters.dingtalk.exception import LegacyApiRejected
from nonebot.adapters.dingtalk.message import Attachment

from .auth import fetch_legacy_token

if TYPE_CHECKING:
    from nonebot.adapters.dingtalk.adapter import Adapter
    from nonebot.adapters.dingtalk.bot import Bot


async def _upload(adapter: "Adapter", data: dict[str, Any], token: str) -> str:
    return await media.upload_media(
        adapter,
        token,
        data["data"],
        data["filename"],
        media_type=data.get("media_type", "file"),
        content_type=data.get("content_type"),
    )


async def upload(adapter: "Adapter", bot: "Bot", data: dict[str, Any]) -> Any:
    try:
        return await _upload(adapter, data, await bot.get_access_token())
    except LegacyApiRejected as exc:
        if exc.code not in media.TOKEN_EXPIRED_ERRCODES:
            raise
    # Retry once with a legacy token if the upload gateway rejects the current one.
    legacy_token, _ = await fetch_legacy_token(adapter, bot.self_id, bot.bot_config.client_secret.get_secret_value())
    return await _upload(adapter, data, legacy_token)


async def get_file_url(adapter: "Adapter", bot: "Bot", data: dict[str, Any], *, limit: int = 0) -> str:
    code = data["download_code"]
    if isinstance(code, Attachment):
        if limit and code.size is not None and code.size > limit:
            raise ValueError(f"DingTalk file size ({code.size} bytes) exceeds max_bytes ({limit}).")
        code = code.download_code
    if not isinstance(code, str) or not code.strip():
        raise ValueError("download_code must be a non-empty string.")
    return await media.get_file_download_url(adapter, bot.self_id, await bot.get_access_token(), code.strip())


def _download_limits(data: dict[str, Any], default_limit: int) -> tuple[int, int]:
    limit = default_limit if data.get("max_bytes") is None else data["max_bytes"]
    if type(limit) is not int or limit < 0:
        raise ValueError("max_bytes must be a non-negative integer.")
    chunk_size = data.get("chunk_size", media.DEFAULT_CHUNK_SIZE)
    if type(chunk_size) is not int or chunk_size <= 0:
        raise ValueError("chunk_size must be a positive integer.")
    return limit, chunk_size


async def download_bytes(adapter: "Adapter", bot: "Bot", data: dict[str, Any]) -> bytes:
    limit, chunk_size = _download_limits(data, adapter.dingtalk_config.dingtalk_max_download_bytes)
    url = await get_file_url(adapter, bot, data, limit=limit)
    return await media.download_bytes(adapter, url, max_bytes=limit, chunk_size=chunk_size)


async def download_to_path(adapter: "Adapter", bot: "Bot", data: dict[str, Any]) -> int:
    limit, chunk_size = _download_limits(data, 0)
    url = await get_file_url(adapter, bot, data, limit=limit)
    return await media.download_to_path(
        adapter, url, Path(data["dest"]), max_bytes=limit, chunk_size=chunk_size, filename=data.get("filename")
    )
