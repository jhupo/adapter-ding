"""DingTalk credentials supplied by the host project."""

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator


class BotConfig(BaseModel):
    """Validated credentials for a Stream connection."""

    model_config = ConfigDict(hide_input_in_errors=True, populate_by_name=True)

    client_id: str = Field(alias="DINGTALK_CLIENT_ID", min_length=1)
    client_secret: SecretStr = Field(alias="DINGTALK_SECRET", min_length=1)


class Config(BaseModel):
    """DingTalk fields advertised in plugin metadata."""

    model_config = ConfigDict(populate_by_name=True, hide_input_in_errors=True)
    dingtalk_bots: list[BotConfig] = Field(default_factory=list)
    dingtalk_max_download_bytes: int = Field(default=50 * 1024 * 1024, ge=0)
    dingtalk_event_subscriptions: list[str] = Field(
        default_factory=lambda: ["*"],
        min_length=1,
    )
    dingtalk_request_timeout: float = Field(default=30.0, gt=0)

    @field_validator("dingtalk_bots")
    @classmethod
    def unique_bots(cls, bots: list[BotConfig]) -> list[BotConfig]:
        if len({bot.client_id for bot in bots}) != len(bots):
            raise ValueError("Duplicate DINGTALK_CLIENT_ID in DINGTALK_BOTS.")
        return bots
