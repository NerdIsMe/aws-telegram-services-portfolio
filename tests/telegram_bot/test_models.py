from pydantic import ValidationError
import pytest

from infra.lambdas.telegram_bot_invoke.models import TelegramBotRequest


def test_telegram_bot_request_accepts_broadcast_payload() -> None:
    request = TelegramBotRequest.model_validate(
        {
            "action": "broadcast",
            "bot_name": "news",
            "message_text": "hello",
        }
    )

    assert request.action == "broadcast"
    assert request.bot_name == "news"
    assert request.message_text == "hello"


def test_telegram_bot_request_requires_message_for_send_actions() -> None:
    with pytest.raises(ValidationError):
        TelegramBotRequest.model_validate(
            {
                "action": "send_message_to_chat",
                "bot_name": "news",
                "telegram_chat_id": "123",
            }
        )


def test_telegram_bot_request_allows_poll_updates_without_message() -> None:
    request = TelegramBotRequest.model_validate(
        {
            "action": "poll_updates",
            "bot_name": "news",
        }
    )

    assert request.action == "poll_updates"
    assert request.message_text is None