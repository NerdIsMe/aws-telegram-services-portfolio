from datetime import datetime, timezone

from telegram import KeyboardButton, ReplyKeyboardMarkup, Update
from telegram.ext import ContextTypes

from bot.models import VerifiedUser
from bot.storage import BotStorage, normalize_phone_number


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    contact_button = KeyboardButton(text="📱 Share my phone number", request_contact=True)
    custom_keyboard = [[contact_button]]
    reply_markup = ReplyKeyboardMarkup(custom_keyboard, resize_keyboard=True, one_time_keyboard=True)

    await update.message.reply_text(
        "Hello! To register your account, please click the button below to share your phone number:",
        reply_markup=reply_markup,
    )


def build_contact_handler(storage: BotStorage):
    async def handle_contact(update: Update, context: ContextTypes.DEFAULT_TYPE):
        del context
        contact = update.message.contact
        sender = update.effective_user

        if contact.user_id != sender.id:
            await update.message.reply_text(
                "Please use the button to share your own phone number. Forwarded or manual contacts are not accepted."
            )
            return

        phone_number = contact.phone_number
        user_id = contact.user_id
        first_name = contact.first_name

        whitelist_lookup = storage.get_whitelist_lookup()
        normalized_phone_number = normalize_phone_number(phone_number)
        matched_whitelist_entry = whitelist_lookup.get(normalized_phone_number)

        if not matched_whitelist_entry:
            await update.message.reply_text(
                "Your phone number is not in the whitelist, so this account was not verified."
            )
            return

        verified_user = VerifiedUser(
            telegram_user_id=user_id,
            telegram_chat_id=update.effective_chat.id,
            telegram_first_name=first_name,
            telegram_username=sender.username,
            whitelist_name=matched_whitelist_entry.get("name", first_name),
            phone_number=phone_number,
            normalized_phone_number=normalized_phone_number,
            verified_at=datetime.now(timezone.utc).isoformat(),
        )
        storage.upsert_verified_user(verified_user)

        await update.message.reply_text(
            f"Thank you, {matched_whitelist_entry.get('name', first_name)}!\n"
            f"Your Telegram ID is: {user_id}\n"
            f"Your Phone Number is: {phone_number}\n"
            "Your account has been verified and saved."
        )

    return handle_contact