from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from typing import Any

import boto3

from utils import load_personal_account
from utils import normalize_non_empty_string


LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
logging.basicConfig(level=LOG_LEVEL)
logging.getLogger().setLevel(LOG_LEVEL)
LOGGER = logging.getLogger(__name__)
LOGGER.setLevel(LOG_LEVEL)

S3_CLIENT = boto3.client("s3")
PERSONAL_ACCOUNT_S3_BUCKET = os.environ["PERSONAL_ACCOUNT_S3_BUCKET"]
PERSONAL_ACCOUNT_S3_KEY = os.environ["PERSONAL_ACCOUNT_S3_KEY"]
TELEGRAM_BOT_NAME = os.environ["TELEGRAM_BOT_NAME"]
PERSONAL_ACCOUNT = load_personal_account(
    s3_client=S3_CLIENT,
    bucket_name=PERSONAL_ACCOUNT_S3_BUCKET,
    object_key=PERSONAL_ACCOUNT_S3_KEY,
)


def lambda_handler(event: Mapping[str, Any], context: Any) -> dict[str, Any]:
    del context
    LOGGER.info("Verifying Telegram request")

    message = read_mapping(event, "message")
    user = read_mapping(message, "from")
    chat = read_mapping(message, "chat")

    telegram_user_id = normalize_non_empty_string(
        user.get("id"),
        "telegram_user_id",
    )
    telegram_chat_id = normalize_non_empty_string(
        chat.get("id"),
        "telegram_chat_id",
    )

    if telegram_user_id != PERSONAL_ACCOUNT["telegram_user_id"]:
        LOGGER.warning("Rejected Telegram request for unauthorized user_id=%s", telegram_user_id)
        raise PermissionError("telegram_user_id is not authorized")

    authorized_chat_id = PERSONAL_ACCOUNT.get("telegram_chat_id")
    if authorized_chat_id is not None and telegram_chat_id != authorized_chat_id:
        LOGGER.warning("Rejected Telegram request for unauthorized chat_id=%s", telegram_chat_id)
        raise PermissionError("telegram_chat_id is not authorized")

    LOGGER.info("Verified Telegram request for chat_id=%s", telegram_chat_id)
    return {
        "bot_name": TELEGRAM_BOT_NAME,
        "message": message,
        "telegram_user_id": telegram_user_id,
        "telegram_chat_id": telegram_chat_id,
    }


def read_mapping(payload: Mapping[str, Any], field_name: str) -> Mapping[str, Any]:
    value = payload.get(field_name)
    if not isinstance(value, Mapping):
        raise ValueError(f"{field_name} must be an object")
    return value