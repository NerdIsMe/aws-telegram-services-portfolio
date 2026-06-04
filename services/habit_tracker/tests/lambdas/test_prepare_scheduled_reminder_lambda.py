from __future__ import annotations

import importlib.util
import io
import json
import sys
from types import ModuleType
from types import SimpleNamespace

import pytest

from services.habit_tracker.config import HABIT_TRACKER_LAMBDA_ROOT


LAMBDA_DIR = HABIT_TRACKER_LAMBDA_ROOT / "scheduled-reminder-prepare"
if str(LAMBDA_DIR) not in sys.path:
    sys.path.insert(0, str(LAMBDA_DIR))


class FakeS3Client:
    def __init__(self, objects: dict[str, bytes]) -> None:
        self.objects = objects

    def get_object(self, Bucket: str, Key: str) -> dict[str, object]:
        try:
            body = self.objects[f"{Bucket}/{Key}"]
        except KeyError as exc:
            raise AssertionError(f"Unexpected S3 object request: {Bucket}/{Key}") from exc
        return {
            "Body": io.BytesIO(body),
            "Bucket": Bucket,
            "Key": Key,
        }


def build_fake_boto3_module(objects: dict[str, bytes]) -> ModuleType:
    fake_boto3 = ModuleType("boto3")
    fake_boto3.client = lambda service_name: _build_client(service_name, objects)
    return fake_boto3


def _build_client(service_name: str, objects: dict[str, bytes]) -> object:
    if service_name != "s3":
        raise AssertionError(f"Unexpected service name: {service_name}")
    return FakeS3Client(objects)


def load_lambda_function(monkeypatch: pytest.MonkeyPatch, payload: object):
    monkeypatch.setenv(
        "PERSONAL_ACCOUNT_S3_BUCKET",
        "my-telegram-bots-123456789012-us-east-1-an",
    )
    monkeypatch.setenv("PERSONAL_ACCOUNT_S3_KEY", "personal_account.json")
    monkeypatch.setenv("S3_BUCKET_NAME", "bucket")
    monkeypatch.setenv("S3_PREFIX", "habit-tracker")
    monkeypatch.setenv("TELEGRAM_BOT_NAME", "habit-tracker")
    prompt = (
        "[SYSTEM MESSAGE]\n"
        "Instructions:\n"
        "1. Read the user's live status in MEMORY.md, including the Scheduled Reminder column, and use the existing chat/checkpoint history as context for what has already been sent.\n"
        "2. Classify the current time into one broad period label and use that label consistently for dedupe: morning, afternoon, evening, or night.\n"
        "3. If there is nothing due or newly worth calling out right now, send a brief, time-appropriate greeting for the current period.\n"
        "4. If a greeting-only message was already sent in the same period label, return exactly [skip reminder] with [] brackets.\n"
        "5. If one or more habits should be reminded now, remind the user clearly.\n"
        "6. If a materially similar habit reminder was already sent in the same period label and the urgency has not meaningfully changed, return exactly [skip reminder].\n"
        "7. A later reminder in the same period is still allowed when something is materially closer, newly due, or has changed from a future reminder into a due-now reminder, even if Scheduled Reminder is already marked COMPLETED.\n"
        "8. When you send a real habit reminder for a live-status row, mark that row's Scheduled Reminder value as COMPLETED for the current window. Greeting-only messages do not require a live-status update.\n"
        "9. Return only the exact user-facing message to send, or exactly [skip reminder].\n"
    )
    objects = {
        "my-telegram-bots-123456789012-us-east-1-an/personal_account.json": json.dumps(
            payload
        ).encode("utf-8"),
        "bucket/habit-tracker/system_prompts/system_messages/reminder.md": prompt.encode(
            "utf-8"
        ),
    }
    monkeypatch.setitem(sys.modules, "boto3", build_fake_boto3_module(objects))
    module_name = "prepare_scheduled_reminder_lambda_function"
    sys.modules.pop(module_name, None)
    spec = importlib.util.spec_from_file_location(
        module_name,
        LAMBDA_DIR / "lambda_function.py",
    )
    if spec is None or spec.loader is None:
        raise AssertionError("Failed to build module spec for reminder lambda")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def test_lambda_handler_builds_scheduled_reminder_payload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lambda_function = load_lambda_function(
        monkeypatch,
        {
            "telegram_user_id": "user-1",
            "telegram_chat_id": "chat-1",
        },
    )

    result = lambda_function.lambda_handler({}, SimpleNamespace())

    assert result == {
        "bot_name": "habit-tracker",
        "telegram_user_id": "user-1",
        "telegram_chat_id": "chat-1",
        "agent_request": {
            "message": lambda_function.load_text_file(
                s3_client=lambda_function.S3_CLIENT,
                bucket_name=lambda_function.S3_BUCKET_NAME,
                object_key=lambda_function.SYSTEM_MESSAGE_KEY,
            ),
            "thread_id": "chat-1",
        },
    }

    system_message = result["agent_request"]["message"]

    assert "return exactly [skip reminder]" in system_message
    assert "Scheduled Reminder column" in system_message
    assert "greeting-only message was already sent in the same period label" in (
        system_message
    )
    assert "urgency has not meaningfully changed" in system_message
    assert "mark that row's Scheduled Reminder value as COMPLETED" in (
        system_message
    )


def test_lambda_handler_accepts_single_account_array_payload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lambda_function = load_lambda_function(
        monkeypatch,
        [
            {
                "telegramUserId": "user-1",
                "telegramChatId": "chat-1",
            }
        ],
    )

    result = lambda_function.lambda_handler({}, SimpleNamespace())

    assert result["telegram_chat_id"] == "chat-1"


def test_lambda_handler_requires_telegram_chat_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lambda_function = load_lambda_function(
        monkeypatch,
        {
            "telegram_user_id": "user-1",
        },
    )

    with pytest.raises(ValueError, match="telegram_chat_id"):
        lambda_function.lambda_handler({}, SimpleNamespace())