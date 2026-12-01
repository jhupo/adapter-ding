"""DingTalk errors reported to NoneBot callers."""

from nonebot.exception import ActionFailed, AdapterException, NetworkError


class StreamProtocolError(AdapterException):
    def __init__(self, message: str) -> None:
        super().__init__("dingtalk", message)


class NetworkFailure(NetworkError):
    def __init__(self, message: str) -> None:
        super().__init__("dingtalk", message)


class ReplyRejected(ActionFailed):
    def __init__(self, code: int) -> None:
        super().__init__("dingtalk", f"DingTalk rejected the reply (errcode={code}).")
        self.code = code
