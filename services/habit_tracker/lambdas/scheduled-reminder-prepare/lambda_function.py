from __future__ import annotations

import logging
import os
from typing import Any

import boto3

from reminder_utils import load_personal_account
from reminder_utils import load_text_file


LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
logging.basicConfig(level=LOG_LEVEL)
logging.getLogger().setLevel(LOG_LEVEL)
LOGGER = logging.getLogger(__name__)
LOGGER.setLevel(LOG_LEVEL)

S3_CLIENT = boto3.client("s3")
PERSONAL_ACCOUNT_S3_BUCKET = os.environ["PERSONAL_ACCOUNT_S3_BUCKET"]
PERSONAL_ACCOUNT_S3_KEY = os.environ["PERSONAL_ACCOUNT_S3_KEY"]
S3_BUCKET_NAME = os.environ["S3_BUCKET_NAME"]
S3_PREFIX = os.environ["S3_PREFIX"]
TELEGRAM_BOT_NAME = os.environ["TELEGRAM_BOT_NAME"]

NORMALIZED_S3_PREFIX = S3_PREFIX.strip("/")
S3_PREFIX_ROOT = "" if not NORMALIZED_S3_PREFIX else f"{NORMALIZED_S3_PREFIX}/"
SYSTEM_MESSAGE_KEY = f"{S3_PREFIX_ROOT}system_prompts/system_messages/reminder.md"


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    del event, context
    LOGGER.info("Preparing scheduled reminder payload")

    personal_account = load_personal_account(
        s3_client=S3_CLIENT,
        bucket_name=PERSONAL_ACCOUNT_S3_BUCKET,
        object_key=PERSONAL_ACCOUNT_S3_KEY,
    )
    system_message = load_text_file(
        s3_client=S3_CLIENT,
        bucket_name=S3_BUCKET_NAME,
        object_key=SYSTEM_MESSAGE_KEY,
    )
    telegram_user_id = personal_account["telegram_user_id"]
    telegram_chat_id = personal_account["telegram_chat_id"]

    LOGGER.info("Prepared scheduled reminder payload for chat_id=%s", telegram_chat_id)
    return {
        "bot_name": TELEGRAM_BOT_NAME,
        "telegram_user_id": telegram_user_id,
        "telegram_chat_id": telegram_chat_id,
        "agent_request": {
            "message": system_message,
            "thread_id": telegram_chat_id,
        },
    }