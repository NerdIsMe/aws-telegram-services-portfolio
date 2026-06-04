from telegram.ext import Application, CommandHandler, MessageHandler, filters

from bot.handlers import build_contact_handler, start_command
from bot.storage import BotStorage


def build_application(bot_token: str, storage: BotStorage) -> Application:
    application = Application.builder().token(bot_token).build()
    application.add_handler(CommandHandler("start", start_command))
    application.add_handler(MessageHandler(filters.CONTACT, build_contact_handler(storage)))
    return application