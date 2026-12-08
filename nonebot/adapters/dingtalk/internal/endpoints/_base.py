"""钉钉开放平台 HTTP 接口处理器的公共部分。"""

from collections.abc import Awaitable, Callable
import json
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

from nonebot.drivers import Request
from yarl import URL

from nonebot.adapters.dingtalk.exception import (
    ApiRejected,
    NetworkFailure,
    ReplyRejected,
    StreamProtocolError,
)

if TYPE_CHECKING:
    from nonebot.adapters.dingtalk.adapter import Adapter
    from nonebot.adapters.dingtalk.bot import Bot

NEW_GATEWAY = "https://api.dingtalk.com"
OLD_GATEWAY = "https://oapi.dingtalk.com"

EndpointHandler = Callable[["Adapter", "Bot", dict[str, Any]], Awaitable[Any]]

# 新网关在 HTTP 非 2xx 时返回的业务错误码。
BUSINESS_CODES = frozenset(
    {
        "send.too.fast",
        "too.many.group",
        "too.many.people",
        "param.idempotencyConflict",
    }
)


def ensure_dict(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise StreamProtocolError(f"Invalid DingTalk {label} receipt.")
    return value


def require_text(receipt: dict[str, Any], key: str, label: str) -> str:
    value = receipt.get(key)
    if not isinstance(value, str) or not value.strip():
        raise StreamProtocolError(f"DingTalk {label} receipt has no {key}.")
    return value


def parse_errcode_receipt(response: Any, *, label: str) -> dict[str, Any]:
    """校验旧网关 `oapi.dingtalk.com` 含整型 errcode 的 JSON 回执。"""
    if not 200 <= response.status_code < 300:
        raise NetworkFailure(f"DingTalk {label} failed (HTTP {response.status_code}).")
    try:
        receipt = json.loads(response.content or b"null")
    except (UnicodeDecodeError, ValueError) as exc:
        raise StreamProtocolError(f"Invalid DingTalk {label} receipt.") from exc
    if not isinstance(receipt, dict) or "errcode" not in receipt:
        raise StreamProtocolError(f"Invalid DingTalk {label} receipt.")
    if receipt["errcode"] != 0:
        raise ReplyRejected(int(receipt["errcode"]))
    return receipt


def require_id_list(
    value: Any, label: str, *, minimum: int = 1, maximum: int = 20
) -> list[str]:
    if (
        not isinstance(value, (list, tuple))
        or not minimum <= len(value) <= maximum
        or not all(isinstance(item, str) and item.strip() for item in value)
    ):
        raise ValueError(
            f"{label} must contain {minimum} to {maximum} non-empty IDs."
        )
    return list(value)


def _raise_for_error(path: str, response: Any) -> None:
    try:
        body = json.loads(response.content or b"{}")
    except (UnicodeDecodeError, ValueError):
        body = {}
    code = body.get("code") if isinstance(body, dict) else None
    if isinstance(code, str) and code in BUSINESS_CODES:
        raise ApiRejected(code)
    raise NetworkFailure.from_response(path, response)


async def request_json(
    adapter: "Adapter",
    path: str,
    body: dict[str, Any] | None = None,
    *,
    token: str | None = None,
    method: str = "POST",
    query: dict[str, str] | None = None,
) -> dict[str, Any]:
    """调用新网关 `api.dingtalk.com` 并返回 JSON 对象。"""
    url = URL(f"{NEW_GATEWAY}{path}")
    if query:
        # processQueryKey 等参数必须按 URLEncoding 编码，yarl 默认不编码 "/"。
        encoded = "&".join(
            f"{quote(key, safe='')}={quote(str(value), safe='')}"
            for key, value in query.items()
        )
        url = URL(f"{NEW_GATEWAY}{path}?{encoded}", encoded=True)
    headers = {"x-acs-dingtalk-access-token": token} if token else {}
    setup = Request(
        method,
        url,
        headers=headers,
        json=body if method != "GET" else None,
        timeout=adapter.dingtalk_config.dingtalk_request_timeout,
    )
    response = await adapter.request(setup)
    if not 200 <= response.status_code < 300:
        _raise_for_error(path, response)
    try:
        result = json.loads(response.content or b"null")
    except (UnicodeDecodeError, ValueError) as exc:
        raise StreamProtocolError(f"Invalid response from {path}.") from exc
    return ensure_dict(result, path)
