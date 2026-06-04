import asyncio

from telegram.constants import ParseMode
from telegram.error import BadRequest
from telegram.ext import Application

from bot.storage import BotStorage


async def send_message_to_active_verified_users(
    application: Application,
    message_text: str,
    storage: BotStorage,
    max_concurrency: int = 10,
) -> int:
    recipients = storage.get_active_verified_users()
    semaphore = asyncio.Semaphore(max_concurrency)

    async def send_one(recipient) -> bool:
        async with semaphore:
            try:
                await application.bot.send_message(
                    chat_id=recipient.telegram_chat_id,
                    text=message_text,
                    parse_mode=ParseMode.HTML,
                )
            except BadRequest as error:
                raise ValueError(
                    f"Telegram HTML parse failed for chat_id={recipient.telegram_chat_id}: {error}"
                ) from error
            return True

    results = await asyncio.gather(*(send_one(recipient) for recipient in recipients))

    return sum(result is True for result in results)


async def send_message_to_chat(
    application: Application,
    telegram_chat_id: str | int,
    message_text: str,
) -> None:
    try:
        await application.bot.send_message(
            chat_id=telegram_chat_id,
            text=message_text,
            parse_mode=ParseMode.HTML,
        )
    except BadRequest as error:
        raise ValueError(
            f"Telegram HTML parse failed for chat_id={telegram_chat_id}: {error}"
        ) from error