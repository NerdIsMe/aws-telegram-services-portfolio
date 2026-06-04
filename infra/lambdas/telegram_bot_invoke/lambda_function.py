import asyncio
import json
import logging
import os
from functools import lru_cache
from time import monotonic
from typing import Any

import boto3

from bot.app import build_application
from bot.messaging import send_message_to_active_verified_users
from bot.storage import build_storage
from bot.update_polling import process_pending_updates
from models import TelegramBotRequest

BOT_DATA_BUCKET = os.environ["BOT_DATA_BUCKET"]
TELEGRAM_BOTS_SECRET_NAME = os.environ["TELEGRAM_BOTS_SECRET_NAME"]
SECRETS_CLIENT = boto3.client("secretsmanager")
LOGGER = logging.getLogger(__name__)
LOGGER.setLevel(logging.INFO)


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    request = TelegramBotRequest.model_validate(event)
    return asyncio.run(handle_lambda_event(request, context))


async def handle_lambda_event(request: TelegramBotRequest, context: Any) -> dict[str, Any]:
    LOGGER.info(
        "Handling telegram bot action",
        extra={
            "action": request.action,
            "bot_name": request.bot_name,
            "telegram_user_id": request.telegram_user_id,
            "telegram_chat_id": request.telegram_chat_id,
        },
    )

    if request.action == "broadcast":
        return await handle_broadcast_after_poll_updates_event(request, context)

    if request.action == "poll_updates":
        return await handle_poll_updates_event(request, context)

    if request.action == "send_message_to_chat":
        return await handle_send_message_to_chat_event(request, context)

    raise ValueError("Supported actions are broadcast, poll_updates, and send_message_to_chat")


def build_success_response(
    request: TelegramBotRequest,
    context: Any,
    **details: Any,
) -> dict[str, Any]:
    response = {
        "ok": True,
        "bot_name": request.bot_name,
        "action": request.action,
    }

    request_id = getattr(context, "aws_request_id", None)
    if request_id:
        response["request_id"] = request_id

    response.update(details)
    return response


async def handle_broadcast_after_poll_updates_event(
    request: TelegramBotRequest,
    context: Any,
) -> dict[str, Any]:
    poll_updates_result = await handle_poll_updates_event(request, context)
    broadcast_result = await handle_broadcast_event(request, context)

    return build_success_response(
        request,
        context,
        processed_count=poll_updates_result.get("processed_count", 0),
        sent_count=broadcast_result.get("sent_count", 0),
    )


async def handle_broadcast_event(request: TelegramBotRequest, context: Any) -> dict[str, Any]:
    start_time = monotonic()
    LOGGER.info("Starting broadcast handler", extra={"bot_name": request.bot_name})
    storage = build_bot_storage(request.bot_name)
    application = build_application(
        bot_token=get_telegram_bot_token(request.bot_name),
        storage=storage,
    )
    await application.initialize()

    try:
        sent_count = await send_message_to_active_verified_users(
            application,
            request.message_text,
            storage,
        )
    finally:
        await application.shutdown()

    LOGGER.info(
        "Finished broadcast handler",
        extra={
            "bot_name": request.bot_name,
            "sent_count": sent_count,
            "elapsed_seconds": round(monotonic() - start_time, 3),
        },
    )

    return build_success_response(request, context, sent_count=sent_count)


async def handle_poll_updates_event(request: TelegramBotRequest, context: Any) -> dict[str, Any]:
    start_time = monotonic()
    LOGGER.info("Starting poll_updates handler", extra={"bot_name": request.bot_name})
    storage = build_bot_storage(request.bot_name)
    application = build_application(
        bot_token=get_telegram_bot_token(request.bot_name),
        storage=storage,
    )
    await application.initialize()

    try:
        processed_count = await process_pending_updates(application, storage)
    finally:
        await application.shutdown()

    LOGGER.info(
        "Finished poll_updates handler",
        extra={
            "bot_name": request.bot_name,
            "processed_count": processed_count,
            "elapsed_seconds": round(monotonic() - start_time, 3),
        },
    )

    return build_success_response(request, context, processed_count=processed_count)


async def handle_send_message_to_chat_event(
    request: TelegramBotRequest,
    context: Any,
) -> dict[str, Any]:
    start_time = monotonic()
    LOGGER.info(
        "Starting send_message_to_chat handler",
        extra={
            "bot_name": request.bot_name,
            "telegram_user_id": request.telegram_user_id,
            "telegram_chat_id": request.telegram_chat_id,
        },
    )

    async with build_chat_bot(get_telegram_bot_token(request.bot_name)) as bot:
        await bot.send_message(
            chat_id=request.telegram_chat_id,
            text=request.message_text,
            parse_mode="HTML",
        )

    LOGGER.info(
        "Finished send_message_to_chat handler",
        extra={
            "bot_name": request.bot_name,
            "telegram_user_id": request.telegram_user_id,
            "telegram_chat_id": request.telegram_chat_id,
            "elapsed_seconds": round(monotonic() - start_time, 3),
        },
    )

    return build_success_response(
        request,
        context,
        sent_count=1,
        telegram_user_id=request.telegram_user_id,
        telegram_chat_id=request.telegram_chat_id,
    )


def build_bot_storage(bot_name: str):
    return build_storage(bot_data_bucket=BOT_DATA_BUCKET, bot_name=bot_name)


def build_chat_bot(bot_token: str):
    from telegram import Bot

    return Bot(token=bot_token)


@lru_cache(maxsize=32)
def get_telegram_bot_token(bot_name: str) -> str:
    secret_value = SECRETS_CLIENT.get_secret_value(SecretId=TELEGRAM_BOTS_SECRET_NAME)
    secret_payload = json.loads(secret_value["SecretString"])

    if bot_name not in secret_payload:
        raise KeyError(
            f"bot_name '{bot_name}' was not found in secret '{TELEGRAM_BOTS_SECRET_NAME}'"
        )

    return secret_payload[bot_name]