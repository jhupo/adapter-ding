"""DingTalk errors reported to NoneBot callers."""

import json
import re

from nonebot.drivers import Response
from nonebot.exception import ActionFailed, AdapterException, NetworkError


class StreamProtocolError(AdapterException):
    def __init__(self, message: str) -> None:
        super().__init__("dingtalk", message)


class NetworkFailure(NetworkError):
    def __init__(self, message: str) -> None:
        super().__init__("dingtalk", message)

    @classmethod
    def from_response(cls, path: str, response: Response) -> "NetworkFailure":
        try:
            body = json.loads(response.content or b"{}")
        except (UnicodeDecodeError, ValueError):
            body = {}
        body = body if isinstance(body, dict) else {}
        details = body.get("accessdenieddetail")
        scopes = details.get("requiredScopes") if isinstance(details, dict) else None
        fields = [body.get("code"), *(scopes if isinstance(scopes, list) else [])]
        labels = [
            v
            for v in fields
            if isinstance(v, str) and re.fullmatch(r"[\w.:-]{1,160}", v)
        ]
        return cls(
            f"DingTalk {path} failed (HTTP {response.status_code})"
            + (f": {', '.join(labels)}" if labels else ".")
        )


class ReplyRejected(ActionFailed):
    def __init__(self, code: int) -> None:
        super().__init__("dingtalk", f"DingTalk rejected the reply (errcode={code}).")
        self.code = code


class ApiRejected(ActionFailed):
    """新网关返回的业务错误码。"""

    def __init__(self, code: str) -> None:
        super().__init__("dingtalk", f"DingTalk rejected the request (code={code}).")
        self.code = code


class CardDeliveryError(ActionFailed):
    """卡片投放回执中存在失败项。"""

    def __init__(self, failures: list[dict]) -> None:
        super().__init__(
            "dingtalk",
            f"DingTalk failed to deliver {len(failures)} card instance(s).",
        )
        self.failures = failures
