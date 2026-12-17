"""Incoming robot messages and conversation participants."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, Json, SecretStr

OVERFLOW_ERROR_CODE = 20001


class Sender(BaseModel):
    id: str | None = None
    staff_id: str | None = None
    union_id: str | None = None
    display_name: str | None = None
    identity: Literal["internal", "external"] | None = None
    is_admin: bool | None = None


class Conversation(BaseModel):
    id: str | None = None
    kind: Literal["private", "group", "unknown"]
    name: str | None = None


class Mention(BaseModel):
    id: str | None = Field(None, alias="dingtalkId")
    staff_id: str | None = Field(None, alias="staffId")
    union_id: str | None = Field(None, alias="unionId")


class RobotMessageCallback(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)
    msg_id: str = Field("", alias="msgId")
    msgtype: str = "unknown"
    conversation_type: str | None = Field(None, alias="conversationType")
    conversation_id: str | None = Field(None, alias="conversationId")
    conversation_title: str | None = Field(None, alias="conversationTitle")
    staff_id: str | None = Field(None, alias="senderStaffId")
    sender_id: str | None = Field(None, alias="senderId")
    sender_union_id: str | None = Field(None, alias="senderUnionId")
    sender_nick: str | None = Field(None, alias="senderNick")
    sender_corp: str | None = Field(None, alias="senderCorpId")
    sender_platform: str | None = Field(None, alias="senderPlatform")
    bot_corp: str | None = Field(None, alias="chatbotCorpId")
    robot_code: str | None = Field(None, alias="robotCode")
    is_admin: bool | None = Field(None, alias="isAdmin")
    chatbot_user_id: str | None = Field(None, alias="chatbotUserId")
    mentioned: bool = Field(False, alias="isInAtList")
    mentions: list[Mention] = Field(default_factory=list, alias="atUsers")
    create_at: int | None = Field(None, alias="createAt")
    webhook: SecretStr | None = Field(None, alias="sessionWebhook")
    expires_at: int | None = Field(None, alias="sessionWebhookExpiredTime")
    error_code: int | None = Field(None, alias="errorCode")
    error_message: str | None = Field(None, alias="errorMsg")
    text: dict[str, str] = Field(default_factory=dict)
    content: dict[str, Any] | Json[dict[str, Any]] = Field(default_factory=dict)

    @property
    def is_overflow(self) -> bool:
        """An over-quota callback contains error code 20001 instead of message content."""
        return self.error_code == OVERFLOW_ERROR_CODE

    def to_sender(self) -> Sender:
        identity = None
        if self.sender_corp and self.bot_corp:
            identity = "internal" if self.sender_corp == self.bot_corp else "external"
        return Sender(
            id=self.staff_id or self.sender_id,
            staff_id=self.staff_id,
            union_id=self.sender_union_id,
            display_name=self.sender_nick,
            is_admin=self.is_admin,
            identity=identity,
        )
