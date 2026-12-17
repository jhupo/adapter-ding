"""Shared DingTalk HTTP request and response handling."""

from collections.abc import Awaitable, Callable, Sequence
import json
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

from nonebot.drivers import Request, Response
from yarl import URL

from nonebot.adapters.dingtalk.exception import (
    ApiRejected,
    DingTalkProtocolError,
    LegacyApiRejected,
    NetworkFailure,
    parse_error_body,
)

if TYPE_CHECKING:
    from nonebot.adapters.dingtalk.adapter import Adapter
    from nonebot.adapters.dingtalk.bot import Bot

NEW_GATEWAY = "https://api.dingtalk.com"
OLD_GATEWAY = "https://oapi.dingtalk.com"

EndpointHandler = Callable[["Adapter", "Bot", dict[str, Any]], Awaitable[Any]]


BUSINESS_CODES = frozenset(
    {
        "send.too.fast",
        "too.many.group",
        "too.many.people",
        "param.idempotencyConflict",
    }
)


def require_text_param(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a non-empty string.")
    return value


def encode_json_param(value: Any, label: str, limit: int) -> str:
    if isinstance(value, str):
        encoded = value
    elif isinstance(value, dict):
        encoded = json.dumps(value, ensure_ascii=False)
    else:
        raise ValueError(f"{label} must be a dict or a JSON string.")
    if len(encoded.encode("utf-8")) > limit:
        raise ValueError(f"{label} exceeds {limit} bytes.")
    return encoded


def ensure_dict(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise DingTalkProtocolError(f"Invalid DingTalk {label} receipt.")
    return value


def require_text(receipt: dict[str, Any], key: str, label: str) -> str:
    value = receipt.get(key)
    if not isinstance(value, str) or not value.strip():
        raise DingTalkProtocolError(f"DingTalk {label} receipt has no {key}.")
    return value


def parse_errcode_receipt(response: Response, *, label: str) -> dict[str, Any]:
    """Validate a legacy gateway receipt with an integer errcode."""
    if not 200 <= response.status_code < 300:
        raise NetworkFailure(f"DingTalk {label} failed (HTTP {response.status_code}).")
    try:
        receipt = json.loads(response.content or b"null")
    except (UnicodeDecodeError, ValueError) as exc:
        raise DingTalkProtocolError(f"Invalid DingTalk {label} receipt.") from exc
    if not isinstance(receipt, dict) or type(receipt.get("errcode")) is not int:
        raise DingTalkProtocolError(f"Invalid DingTalk {label} receipt.")
    if receipt["errcode"] != 0:
        raise LegacyApiRejected(receipt["errcode"])
    return receipt


def require_id_list(value: Any, label: str, *, minimum: int = 1, maximum: int = 20) -> list[str]:
    if (
        not isinstance(value, Sequence)
        or isinstance(value, str)
        or not minimum <= len(value) <= maximum
        or not all(isinstance(item, str) and item.strip() for item in value)
    ):
        raise ValueError(f"{label} must contain {minimum} to {maximum} non-empty IDs.")
    return list(value)


def validate_proactive_target(group_id: str | None, user_ids: Sequence[str] | None) -> dict[str, Any]:
    if (group_id is None) == (user_ids is None):
        raise ValueError("Specify exactly one of group_id or user_ids.")
    if group_id is not None:
        return {"openConversationId": require_text_param(group_id, "group_id")}
    return {"userIds": require_id_list(user_ids, "user_ids")}


def _raise_for_error(path: str, response: Response) -> None:
    body = parse_error_body(response)
    code = body.get("code")
    if isinstance(code, str) and code in BUSINESS_CODES:
        raise ApiRejected(code)
    raise NetworkFailure.from_error_body(path, response.status_code, body)


async def request_json(
    adapter: "Adapter",
    path: str,
    body: dict[str, Any] | None = None,
    *,
    token: str | None = None,
    method: str = "POST",
    query: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Call the current gateway and require a JSON object response."""
    url = URL(f"{NEW_GATEWAY}{path}")
    if query:
        # Encode slashes in processQueryKey; yarl leaves them unescaped by default.
        encoded = "&".join(f"{quote(key, safe='')}={quote(str(value), safe='')}" for key, value in query.items())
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
        raise DingTalkProtocolError(f"Invalid response from {path}.") from exc
    return ensure_dict(result, path)
