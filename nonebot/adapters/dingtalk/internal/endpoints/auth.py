"""Access tokens for the current and legacy gateways."""

from typing import TYPE_CHECKING

from nonebot.drivers import Request
from yarl import URL

from nonebot.adapters.dingtalk.exception import DingTalkProtocolError

from ._base import OLD_GATEWAY, parse_errcode_receipt, request_json, require_text

if TYPE_CHECKING:
    from nonebot.adapters.dingtalk.adapter import Adapter


async def fetch_access_token(adapter: "Adapter", client_id: str, client_secret: str) -> tuple[str, int]:
    """Return an access token and its lifetime in seconds."""
    receipt = await request_json(
        adapter,
        "/v1.0/oauth2/accessToken",
        {"appKey": client_id, "appSecret": client_secret},
    )
    expire_in = receipt.get("expireIn")
    if not isinstance(expire_in, int):
        raise DingTalkProtocolError("Invalid DingTalk access token response.")
    return require_text(receipt, "accessToken", "access token"), expire_in


async def fetch_legacy_token(adapter: "Adapter", client_id: str, client_secret: str) -> tuple[str, int]:
    """Fetch a legacy token for a single upload retry."""
    url = URL(f"{OLD_GATEWAY}/gettoken").with_query({"appkey": client_id, "appsecret": client_secret})
    response = await adapter.request(Request("GET", url, timeout=adapter.dingtalk_config.dingtalk_request_timeout))
    receipt = parse_errcode_receipt(response, label="gettoken")
    expires_in = receipt.get("expires_in")
    if not isinstance(expires_in, int):
        raise DingTalkProtocolError("Invalid DingTalk gettoken response.")
    return require_text(receipt, "access_token", "gettoken"), expires_in
