from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic.alias_generators import to_camel


class CamelCaseModel(BaseModel):
    """Base model with camelCase alias support."""

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        serialize_by_alias=True,
    )


class InvocationRequest(CamelCaseModel):
    """Validates the direct Lambda invocation payload."""

    message: str = Field(min_length=1)
    thread_id: str = Field(min_length=1)
    bot_name: str | None = None
    telegram_user_id: str | None = None
    telegram_chat_id: str | None = None
    task_token: str | None = None
    mode: Literal["direct_reply", "scheduled_reminder"] = "direct_reply"

    @field_validator("message")
    @classmethod
    def validate_message(cls, value: str) -> str:
        """Normalizes and validates the message text.

        Args:
            value: The raw message text.

        Returns:
            The stripped message text.

        Raises:
            ValueError: If the stripped message is empty.
        """
        stripped_value = value.strip()
        if not stripped_value:
            raise ValueError("message must not be empty")
        return stripped_value

    @field_validator("thread_id")
    @classmethod
    def validate_thread_id(cls, value: str) -> str:
        """Normalizes a required thread identifier."""
        stripped_value = value.strip()
        if not stripped_value:
            raise ValueError("thread_id must not be empty")
        return stripped_value

    @field_validator("bot_name", "telegram_user_id", "telegram_chat_id", "task_token")
    @classmethod
    def validate_optional_non_empty_string(cls, value: str | None) -> str | None:
        """Normalizes optional fields that participate in callback delivery."""
        if value is None:
            return None
        stripped_value = value.strip()
        if not stripped_value:
            raise ValueError("callback delivery fields must not be empty")
        return stripped_value

    @model_validator(mode="after")
    def validate_callback_delivery_fields(self) -> "InvocationRequest":
        """Requires a complete callback-delivery contract when any part is provided."""
        callback_fields = {
            "bot_name": self.bot_name,
            "telegram_user_id": self.telegram_user_id,
            "telegram_chat_id": self.telegram_chat_id,
            "task_token": self.task_token,
        }
        provided_fields = [name for name, value in callback_fields.items() if value is not None]
        if not provided_fields:
            return self

        missing_fields = [name for name, value in callback_fields.items() if value is None]
        if missing_fields:
            missing = ", ".join(missing_fields)
            raise ValueError(f"callback delivery requires fields: {missing}")

        return self