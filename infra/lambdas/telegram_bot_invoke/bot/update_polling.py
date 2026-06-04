from telegram.ext import Application

from bot.storage import BotStorage


async def process_pending_updates(application: Application, storage: BotStorage) -> int:
    next_update_offset = storage.get_next_update_offset()
    updates = await application.bot.get_updates(offset=next_update_offset, timeout=0)

    if not updates:
        return 0

    latest_update_id = next_update_offset
    processed_count = 0

    for update in updates:
        await application.process_update(update)
        processed_count += 1
        latest_update_id = update.update_id + 1

    if latest_update_id is not None:
        storage.set_next_update_offset(latest_update_id)

    return processed_count