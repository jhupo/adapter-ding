"""DingTalk errors reported to NoneBot callers."""

import json
import re

from nonebot.drivers import Response
from nonebot.exception import ActionFailed, AdapterException, NetworkError


class DingTalkProtocolError(AdapterException):
    def __init__(self, message: str) -> None:
        super().__init__("dingtalk", message)


def parse_error_body(response: Response) -> dict:
    try:
        body = json.loads(response.content or b"{}")
    except (ValueError, RecursionError):
        return {}
    return body if isinstance(body, dict) else {}


class NetworkFailure(NetworkError):
    def __init__(self, message: str) -> None:
        super().__init__("dingtalk", message)

    @classmethod
    def from_response(cls, path: str, response: Response) -> "NetworkFailure":
        return cls.from_error_body(path, response.status_code, parse_error_body(response))

    @classmethod
    def from_error_body(cls, path: str, status: int, body: dict) -> "NetworkFailure":
        details = body.get("accessdenieddetail")
        scopes = details.get("requiredScopes") if isinstance(details, dict) else None
        fields = [body.get("code"), *(scopes if isinstance(scopes, list) else [])]
        labels = [v for v in fields if isinstance(v, str) and re.fullmatch(r"[\w.:-]{1,160}", v)]
        return cls(f"DingTalk {path} failed (HTTP {status})" + (f": {', '.join(labels)}" if labels else "."))


class LegacyApiRejected(ActionFailed):
    def __init__(self, code: int) -> None:
        super().__init__("dingtalk", f"DingTalk rejected the legacy API request (errcode={code}).")
        self.code = code


class ApiRejected(ActionFailed):
    """A business error returned by the DingTalk API."""

    def __init__(self, code: str) -> None:
        super().__init__("dingtalk", f"DingTalk rejected the request (code={code}).")
        self.code = code


class CardDeliveryError(ActionFailed):
    """One or more template card deliveries failed."""

    def __init__(self, failures: list[dict]) -> None:
        super().__init__(
            "dingtalk",
            f"DingTalk failed to deliver {len(failures)} card instance(s).",
        )
        self.failures = failures
