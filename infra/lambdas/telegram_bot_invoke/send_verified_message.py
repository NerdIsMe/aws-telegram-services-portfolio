import asyncio
import os
import sys

from bot.app import build_application
from bot.messaging import send_message_to_active_verified_users
from bot.storage import build_storage


def get_bot_token() -> str:
    bot_token = os.getenv("TELEGRAM_BOT_TOKEN")
    if not bot_token:
        raise RuntimeError("Set TELEGRAM_BOT_TOKEN before running send_verified_message.py")

    return bot_token


def get_bot_name() -> str:
    bot_name = os.getenv("BOT_NAME")
    if not bot_name:
        raise RuntimeError("Set BOT_NAME before running send_verified_message.py")
    return bot_name


def get_bot_bucket() -> str:
    bot_data_bucket = os.getenv("BOT_DATA_BUCKET")
    if not bot_data_bucket:
        raise RuntimeError("Set BOT_DATA_BUCKET before running send_verified_message.py")
    return bot_data_bucket


async def main() -> None:
    if len(sys.argv) < 2:
        print('Usage: python3 send_verified_message.py "your message"')
        return

    message_text = " ".join(sys.argv[1:]).strip()
    if not message_text:
        print("Message text cannot be empty.")
        return

    storage = build_storage(bot_data_bucket=get_bot_bucket(), bot_name=get_bot_name())
    application = build_application(bot_token=get_bot_token(), storage=storage)
    await application.initialize()

    try:
        sent_count = await send_message_to_active_verified_users(application, message_text, storage)
    finally:
        await application.shutdown()

    print(f"Sent message to {sent_count} verified user(s).")


if __name__ == "__main__":
    asyncio.run(main())