"""媒体上传与下载接口处理器。"""

from pathlib import Path
from typing import TYPE_CHECKING, Any

from nonebot.adapters.dingtalk.exception import ReplyRejected
from nonebot.adapters.dingtalk.media import (
    DEFAULT_CHUNK_SIZE,
    TOKEN_EXPIRED_ERRCODES,
    download_bytes,
    download_to_path,
    get_file_download_url,
    upload_media,
)

from .auth import fetch_legacy_token

if TYPE_CHECKING:
    from nonebot.adapters.dingtalk.adapter import Adapter
    from nonebot.adapters.dingtalk.bot import Bot


async def _resolve_url(adapter: "Adapter", bot: "Bot", download_code: str) -> str:
    return await get_file_download_url(
        adapter, bot.self_id, await bot.access_token(), download_code
    )


def resolve_max_bytes(adapter: "Adapter", max_bytes: int | None) -> int:
    """未显式指定下载上限时回退到配置项 dingtalk_max_download_bytes。"""
    if max_bytes is not None:
        return max_bytes
    return adapter.dingtalk_config.dingtalk_max_download_bytes


async def _upload(
    adapter: "Adapter", bot: "Bot", data: dict[str, Any], token: str
) -> str:
    return await upload_media(
        adapter,
        token,
        data["data"],
        data["filename"],
        media_type=data.get("media_type", "file"),
        content_type=data.get("content_type"),
    )


async def upload(adapter: "Adapter", bot: "Bot", data: dict[str, Any]) -> Any:
    try:
        return await _upload(adapter, bot, data, await bot.access_token())
    except ReplyRejected as exc:
        if exc.code not in TOKEN_EXPIRED_ERRCODES:
            raise
    # oapi 旧网关可能不认新网关 token，用 gettoken 回退重试一次。
    legacy_token, _ = await fetch_legacy_token(
        adapter, bot.self_id, bot.info.client_secret.get_secret_value()
    )
    return await _upload(adapter, bot, data, legacy_token)


async def file_url(adapter: "Adapter", bot: "Bot", data: dict[str, Any]) -> Any:
    return await _resolve_url(adapter, bot, data["download_code"])


async def download(adapter: "Adapter", bot: "Bot", data: dict[str, Any]) -> Any:
    url = await _resolve_url(adapter, bot, data["download_code"])
    requested = data.get("max_bytes")
    return await download_bytes(
        adapter,
        url,
        max_bytes=resolve_max_bytes(
            adapter, None if requested is None else int(requested)
        ),
        chunk_size=int(data.get("chunk_size", DEFAULT_CHUNK_SIZE)),
    )


async def download_to(adapter: "Adapter", bot: "Bot", data: dict[str, Any]) -> Any:
    url = await _resolve_url(adapter, bot, data["download_code"])
    return await download_to_path(
        adapter,
        url,
        Path(data["dest"]),
        max_bytes=int(data.get("max_bytes") or 0),
        chunk_size=int(data.get("chunk_size", DEFAULT_CHUNK_SIZE)),
        filename=data.get("filename"),
    )
