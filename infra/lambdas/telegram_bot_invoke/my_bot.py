import os

from bot.app import build_application
from bot.storage import build_storage


def get_bot_token() -> str:
    bot_token = os.getenv("TELEGRAM_BOT_TOKEN")
    if not bot_token:
        raise RuntimeError("Set TELEGRAM_BOT_TOKEN before running my_bot.py")

    return bot_token


def get_bot_name() -> str:
    bot_name = os.getenv("BOT_NAME")
    if not bot_name:
        raise RuntimeError("Set BOT_NAME before running my_bot.py")
    return bot_name


def get_bot_bucket() -> str:
    bot_data_bucket = os.getenv("BOT_DATA_BUCKET")
    if not bot_data_bucket:
        raise RuntimeError("Set BOT_DATA_BUCKET before running my_bot.py")
    return bot_data_bucket


if __name__ == "__main__":
    print("Starting bot...")
    app = build_application(
        bot_token=get_bot_token(),
        storage=build_storage(bot_data_bucket=get_bot_bucket(), bot_name=get_bot_name()),
    )

    print("Bot is running! Press Ctrl+C to stop.")
    app.run_polling(poll_interval=1.0)