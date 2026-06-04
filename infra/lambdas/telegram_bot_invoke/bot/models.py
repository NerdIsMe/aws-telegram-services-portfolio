from pydantic import BaseModel


class VerifiedUser(BaseModel):
    telegram_user_id: int
    telegram_chat_id: int
    telegram_first_name: str
    telegram_username: str | None = None
    whitelist_name: str
    phone_number: str
    normalized_phone_number: str
    verified_at: str
    created_at: str | None = None
    last_verified_at: str | None = None
    is_verified: bool = True
    can_receive_messages: bool = True