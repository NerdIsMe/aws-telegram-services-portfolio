from __future__ import annotations

import importlib.util
import io
import json
import sys
from types import ModuleType
from types import SimpleNamespace

import pytest

from services.habit_tracker.config import HABIT_TRACKER_LAMBDA_ROOT


LAMBDA_DIR = HABIT_TRACKER_LAMBDA_ROOT / "telegram-request-verify"


class FakeS3Client:
    def __init__(self, payload: object) -> None:
        self.payload = payload

    def get_object(self, Bucket: str, Key: str) -> dict[str, object]:
        return {
            "Body": io.BytesIO(json.dumps(self.payload).encode("utf-8")),
            "Bucket": Bucket,
            "Key": Key,
        }


def build_fake_boto3_module(payload: object) -> ModuleType:
    fake_boto3 = ModuleType("boto3")
    fake_boto3.client = lambda service_name: _build_client(service_name, payload)
    return fake_boto3


def _build_client(service_name: str, payload: object) -> object:
    if service_name != "s3":
        raise AssertionError(f"Unexpected service name: {service_name}")
    return FakeS3Client(payload)


def load_lambda_function(monkeypatch: pytest.MonkeyPatch, payload: object):
    lambda_dir = str(LAMBDA_DIR)

    monkeypatch.setenv(
        "PERSONAL_ACCOUNT_S3_BUCKET",
        "my-telegram-bots-123456789012-us-east-1-an",
    )
    monkeypatch.setenv("PERSONAL_ACCOUNT_S3_KEY", "personal_account.json")
    monkeypatch.setenv("TELEGRAM_BOT_NAME", "habit-tracker")
    monkeypatch.setitem(sys.modules, "boto3", build_fake_boto3_module(payload))
    while lambda_dir in sys.path:
        sys.path.remove(lambda_dir)
    sys.path.insert(0, lambda_dir)
    module_name = "verify_telegram_request_lambda_function"
    sys.modules.pop("utils", None)
    sys.modules.pop(module_name, None)
    spec = importlib.util.spec_from_file_location(
        module_name,
        LAMBDA_DIR / "lambda_function.py",
    )
    if spec is None or spec.loader is None:
        raise AssertionError("Failed to build module spec for verifier lambda")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def test_lambda_handler_accepts_the_single_personal_account(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lambda_function = load_lambda_function(
        monkeypatch,
        {
            "telegram_user_id": "user-1",
        },
    )

    result = lambda_function.lambda_handler(
        {
            "message": {
                "text": "  check in  ",
                "from": {"id": "user-1"},
                "chat": {"id": "chat-1", "type": "private"},
            },
        },
        SimpleNamespace(),
    )

    assert result == {
        "bot_name": "habit-tracker",
        "message": {
            "text": "  check in  ",
            "from": {"id": "user-1"},
            "chat": {"id": "chat-1", "type": "private"},
        },
        "telegram_user_id": "user-1",
        "telegram_chat_id": "chat-1",
    }


def test_lambda_handler_rejects_an_unverified_chat(monkeypatch: pytest.MonkeyPatch) -> None:
    lambda_function = load_lambda_function(
        monkeypatch,
        [
            {
                "telegramUserId": "user-1",
                "telegramChatId": "chat-1",
            }
        ],
    )

    with pytest.raises(PermissionError):
        lambda_function.lambda_handler(
            {
                "message": {
                    "text": "check in",
                    "from": {"id": "user-1"},
                    "chat": {"id": "chat-2"},
                },
            },
            SimpleNamespace(),
        )


def test_lambda_handler_allows_any_chat_when_personal_account_has_no_chat_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lambda_function = load_lambda_function(
        monkeypatch,
        {
            "telegram_user_id": "user-1",
        },
    )

    result = lambda_function.lambda_handler(
        {
            "message": {
                "text": "check in",
                "from": {"id": "user-1"},
                "chat": {"id": "chat-99"},
            },
        },
        SimpleNamespace(),
    )

    assert result["telegram_chat_id"] == "chat-99"


def test_lambda_handler_requires_nested_message_structure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lambda_function = load_lambda_function(
        monkeypatch,
        {
            "telegram_user_id": "user-1",
            "telegram_chat_id": "chat-1",
        },
    )

    with pytest.raises(ValueError):
        lambda_function.lambda_handler(
            {
                "message": "check in",
            },
            SimpleNamespace(),
        )