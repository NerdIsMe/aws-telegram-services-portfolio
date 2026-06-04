from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator, model_validator


class TelegramBotRequest(BaseModel):
    bot_name: str
    action: Literal["broadcast", "poll_updates", "send_message_to_chat"]
    message_text: str | None = None
    telegram_user_id: str | None = None
    telegram_chat_id: str | int | None = None

    model_config = ConfigDict(str_strip_whitespace=True)

    @field_validator("telegram_user_id", mode="before")
    @classmethod
    def normalize_telegram_user_id(cls, value: object) -> object:
        if value is None:
            return value
        return str(value)

    @model_validator(mode="after")
    def validate_action_payload(self) -> "TelegramBotRequest":
        if self.action == "broadcast" and not self.message_text:
            raise ValueError("message_text is required for broadcast")

        if self.action == "send_message_to_chat":
            if not self.message_text:
                raise ValueError("message_text is required for send_message_to_chat")
            if not self.telegram_user_id:
                raise ValueError("telegram_user_id is required for send_message_to_chat")
            if self.telegram_chat_id in (None, ""):
                raise ValueError("telegram_chat_id is required for send_message_to_chat")

        return self