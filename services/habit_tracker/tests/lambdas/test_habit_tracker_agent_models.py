from __future__ import annotations

import importlib
import sys

import pytest

from services.habit_tracker.config import HABIT_TRACKER_LAMBDA_ROOT


LAMBDA_DIR = HABIT_TRACKER_LAMBDA_ROOT / "habit-tracker-agent"
if str(LAMBDA_DIR) not in sys.path:
    sys.path.insert(0, str(LAMBDA_DIR))


def load_models_module():
    sys.modules.pop("models", None)
    return importlib.import_module("models")


def test_invocation_request_trims_message() -> None:
    models = load_models_module()

    request = models.InvocationRequest.model_validate(
        {"message": "  hello  ", "thread_id": "  telegram-chat-8349171344  "}
    )

    assert request.message == "hello"
    assert request.thread_id == "telegram-chat-8349171344"


def test_invocation_request_rejects_empty_message() -> None:
    models = load_models_module()

    with pytest.raises(ValueError):
        models.InvocationRequest.model_validate(
            {"message": "   ", "thread_id": "telegram-chat-8349171344"}
        )