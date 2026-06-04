from __future__ import annotations

from contextlib import contextmanager
import importlib.util
import json
import sys
from types import ModuleType
from types import SimpleNamespace

from botocore.exceptions import ClientError
import pytest

from services.habit_tracker.config import HABIT_TRACKER_LAMBDA_ROOT


LAMBDA_DIR = HABIT_TRACKER_LAMBDA_ROOT / "habit-tracker-agent"
LAMBDA_FILE = LAMBDA_DIR / "lambda_function.py"
MODULE_NAME = "habit_tracker_agent_lambda_function_test"


class FakeSecretsClient:
    def get_secret_value(self, SecretId: str) -> dict[str, str]:
        return {"SecretString": json.dumps({"habit_tracker_api_key": f"secret-for-{SecretId}"})}


class FakeS3Client:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def head_object(self, Bucket: str, Key: str) -> dict[str, object]:
        del Bucket
        if Key not in self.objects:
            raise ClientError(
                {
                    "Error": {"Code": "404", "Message": "Not Found"},
                    "ResponseMetadata": {"HTTPStatusCode": 404},
                },
                "HeadObject",
            )
        return {"ContentLength": len(self.objects[Key])}

    def download_file(self, bucket: str, key: str, destination: str) -> None:
        from pathlib import Path

        path = Path(destination)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("cached", encoding="utf-8")

    def upload_file(self, source: str, bucket: str, key: str) -> None:
        del source, bucket, key

    def get_paginator(self, name: str) -> SimpleNamespace:
        del name
        return SimpleNamespace(paginate=lambda **kwargs: [])

    def delete_object(self, Bucket: str, Key: str) -> None:
        del Bucket
        self.objects.pop(Key, None)

    def put_object(
        self,
        *,
        Bucket: str,
        Key: str,
        Body: bytes,
        ContentType: str,
        IfNoneMatch: str,
    ) -> dict[str, object]:
        del Bucket, ContentType
        if IfNoneMatch == "*" and Key in self.objects:
            raise ClientError({"Error": {"Code": "PreconditionFailed"}}, "PutObject")
        self.objects[Key] = Body
        return {}

    def get_object(self, Bucket: str, Key: str) -> dict[str, object]:
        del Bucket
        if Key not in self.objects:
            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
        return {"Body": SimpleNamespace(read=lambda: self.objects[Key])}


class FakeSession:
    def client(self, service_name: str) -> object:
        if service_name == "s3":
            return FakeS3Client()
        if service_name == "secretsmanager":
            return FakeSecretsClient()
        if service_name == "stepfunctions":
            return SimpleNamespace(
                send_task_success=lambda **kwargs: kwargs,
                send_task_failure=lambda **kwargs: kwargs,
            )
        raise AssertionError(f"Unexpected service name: {service_name}")


def build_fake_boto3_module() -> ModuleType:
    fake_boto3 = ModuleType("boto3")
    fake_boto3.session = SimpleNamespace(Session=lambda: FakeSession())
    return fake_boto3


def load_lambda_function(monkeypatch: pytest.MonkeyPatch):
    lambda_dir = str(LAMBDA_DIR)
    fake_runtime_module = ModuleType("habit_tracker_agent_runtime")
    fake_runtime_module.invoke_habit_tracker_agent = lambda **kwargs: "agent:hi"

    monkeypatch.setenv("S3_BUCKET_NAME", "bucket")
    monkeypatch.setenv("S3_PREFIX", "habit-tracker/")
    monkeypatch.setenv("SECRETS_MANAGER_SECRET_NAME", "my-telegram/gemini")
    monkeypatch.setenv("SECRETS_MANAGER_SECRET_KEY", "habit_tracker_api_key")
    monkeypatch.setenv("GOOGLE_MODEL_ID", "gemini-3.1-flash-lite-preview")
    monkeypatch.setenv("GOOGLE_MODEL_INPUT_COST_PER_MILLION", "0.25")
    monkeypatch.setenv("GOOGLE_MODEL_CACHED_INPUT_COST_PER_MILLION", "0.025")
    monkeypatch.setenv("GOOGLE_MODEL_OUTPUT_COST_PER_MILLION", "1.5")
    monkeypatch.setitem(sys.modules, "boto3", build_fake_boto3_module())
    monkeypatch.setitem(sys.modules, "habit_tracker_agent_runtime", fake_runtime_module)
    while lambda_dir in sys.path:
        sys.path.remove(lambda_dir)
    sys.path.insert(0, lambda_dir)
    sys.modules.pop("utils", None)
    sys.modules.pop("models", None)
    sys.modules.pop(MODULE_NAME, None)
    module_spec = importlib.util.spec_from_file_location(MODULE_NAME, LAMBDA_FILE)
    assert module_spec is not None and module_spec.loader is not None
    module = importlib.util.module_from_spec(module_spec)
    sys.modules[MODULE_NAME] = module
    module_spec.loader.exec_module(module)
    return module


def test_lambda_handler_requires_thread_id(monkeypatch: pytest.MonkeyPatch) -> None:
    lambda_function = load_lambda_function(monkeypatch)
    with pytest.raises(ValueError):
        lambda_function.lambda_handler({"message": "hi"}, None)


def test_lambda_handler_prefers_request_thread_id(monkeypatch: pytest.MonkeyPatch) -> None:
    lambda_function = load_lambda_function(monkeypatch)
    captured_calls: list[dict[str, object]] = []

    def fake_invoke(**kwargs):
        captured_calls.append(kwargs)
        return "agent:hi"

    monkeypatch.setattr(lambda_function, "invoke_habit_tracker_agent", fake_invoke)

    assert (
        lambda_function.lambda_handler(
            {"message": "hi", "thread_id": "telegram-chat-8349171344"},
            None,
        )
        == "agent:hi"
    )

    assert captured_calls == [
        {
            **captured_calls[0],
            "thread_id": "telegram-chat-8349171344",
            "message": "hi",
            "input_cost_per_million": 0.25,
            "cached_input_cost_per_million": 0.025,
            "output_cost_per_million": 1.5,
        }
    ]


def test_lambda_handler_rejects_empty_message(monkeypatch: pytest.MonkeyPatch) -> None:
    lambda_function = load_lambda_function(monkeypatch)

    with pytest.raises(ValueError):
        lambda_function.lambda_handler({"message": "   ", "thread_id": "thread-1"}, None)


def test_lambda_handler_returns_busy_message_when_lock_times_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lambda_function = load_lambda_function(monkeypatch)
    calls: list[str] = []

    @contextmanager
    def locked_forever(**kwargs):
        del kwargs
        raise lambda_function.AgentBusyError("busy")
        yield

    monkeypatch.setattr(lambda_function, "s3_write_lock", locked_forever)
    monkeypatch.setattr(
        lambda_function,
        "ensure_runtime_state",
        lambda **kwargs: calls.append("ensure_runtime_state"),
    )
    monkeypatch.setattr(
        lambda_function,
        "invoke_habit_tracker_agent",
        lambda **kwargs: calls.append("invoke_habit_tracker_agent"),
    )
    monkeypatch.setattr(
        lambda_function,
        "persist_runtime_state",
        lambda **kwargs: calls.append("persist_runtime_state"),
    )

    assert (
        lambda_function.lambda_handler({"message": "hi", "thread_id": "thread-1"}, None)
        == lambda_function.AGENT_BUSY_MESSAGE
    )
    assert calls == []


def test_lambda_handler_syncs_runtime_only_while_lock_is_held(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lambda_function = load_lambda_function(monkeypatch)
    calls: list[str] = []

    @contextmanager
    def fake_lock(**kwargs):
        del kwargs
        calls.append("lock-enter")
        try:
            yield
        finally:
            calls.append("lock-exit")

    def fake_ensure_runtime_state(**kwargs):
        del kwargs
        calls.append("ensure_runtime_state")

    def fake_invoke(**kwargs):
        del kwargs
        calls.append("invoke_habit_tracker_agent")
        return "agent:hi"

    def fake_persist_runtime_state(**kwargs):
        del kwargs
        calls.append("persist_runtime_state")

    monkeypatch.setattr(lambda_function, "s3_write_lock", fake_lock)
    monkeypatch.setattr(lambda_function, "ensure_runtime_state", fake_ensure_runtime_state)
    monkeypatch.setattr(lambda_function, "invoke_habit_tracker_agent", fake_invoke)
    monkeypatch.setattr(lambda_function, "persist_runtime_state", fake_persist_runtime_state)
    monkeypatch.setattr(
        lambda_function,
        "send_step_functions_task_success",
        lambda *args, **kwargs: calls.append("send_task_success"),
    )

    assert (
        lambda_function.lambda_handler({"message": "hi", "thread_id": "thread-1"}, None)
        == "agent:hi"
    )
    assert calls == [
        "lock-enter",
        "ensure_runtime_state",
        "invoke_habit_tracker_agent",
        "persist_runtime_state",
        "lock-exit",
    ]


def test_lambda_handler_sends_callback_before_persisting_runtime_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lambda_function = load_lambda_function(monkeypatch)
    calls: list[str] = []
    callback_payloads: list[dict[str, object]] = []

    @contextmanager
    def fake_lock(**kwargs):
        del kwargs
        calls.append("lock-enter")
        try:
            yield
        finally:
            calls.append("lock-exit")

    monkeypatch.setattr(lambda_function, "s3_write_lock", fake_lock)
    monkeypatch.setattr(
        lambda_function,
        "ensure_runtime_state",
        lambda **kwargs: calls.append("ensure_runtime_state"),
    )

    def fake_invoke(**kwargs):
        calls.append("invoke_habit_tracker_agent")
        kwargs["on_response_ready"]("agent:hi")
        return "agent:hi"

    monkeypatch.setattr(
        lambda_function,
        "invoke_habit_tracker_agent",
        fake_invoke,
    )
    monkeypatch.setattr(
        lambda_function,
        "send_step_functions_task_success",
        lambda *args, **kwargs: callback_payloads.append(kwargs["output"]) or calls.append("send_task_success"),
    )
    monkeypatch.setattr(
        lambda_function,
        "persist_runtime_state",
        lambda **kwargs: calls.append("persist_runtime_state"),
    )

    result = lambda_function.lambda_handler(
        {
            "message": "hi",
            "thread_id": "thread-1",
            "bot_name": "habit-tracker",
            "telegram_user_id": "123",
            "telegram_chat_id": "456",
            "task_token": "token-1",
            "mode": "direct_reply",
        },
        None,
    )

    assert result == "agent:hi"
    assert calls == [
        "lock-enter",
        "ensure_runtime_state",
        "invoke_habit_tracker_agent",
        "send_task_success",
        "persist_runtime_state",
        "lock-exit",
    ]
    assert callback_payloads == [
        {
            "status": "deliver",
            "delivery": {
                "bot_name": "habit-tracker",
                "action": "send_message_to_chat",
                "telegram_user_id": "123",
                "telegram_chat_id": "456",
                "message_text": "agent:hi",
            },
        }
    ]


def test_lambda_handler_returns_skipped_callback_payload_for_reminders(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lambda_function = load_lambda_function(monkeypatch)
    callback_payloads: list[dict[str, object]] = []

    @contextmanager
    def fake_lock(**kwargs):
        del kwargs
        yield

    monkeypatch.setattr(lambda_function, "s3_write_lock", fake_lock)
    monkeypatch.setattr(lambda_function, "ensure_runtime_state", lambda **kwargs: None)

    def fake_invoke(**kwargs):
        kwargs["on_response_ready"]("[skip reminder]")
        return "[skip reminder]"

    monkeypatch.setattr(
        lambda_function,
        "invoke_habit_tracker_agent",
        fake_invoke,
    )
    monkeypatch.setattr(
        lambda_function,
        "send_step_functions_task_success",
        lambda *args, **kwargs: callback_payloads.append(kwargs["output"]),
    )
    monkeypatch.setattr(lambda_function, "persist_runtime_state", lambda **kwargs: None)

    result = lambda_function.lambda_handler(
        {
            "message": "hi",
            "thread_id": "thread-1",
            "bot_name": "habit-tracker",
            "telegram_user_id": "123",
            "telegram_chat_id": "456",
            "task_token": "token-1",
            "mode": "scheduled_reminder",
        },
        None,
    )

    assert result == "[skip reminder]"
    assert callback_payloads == [{"status": "skipped"}]


def test_lambda_handler_fails_callback_when_agent_raises_before_callback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lambda_function = load_lambda_function(monkeypatch)
    failure_payloads: list[dict[str, object]] = []

    @contextmanager
    def fake_lock(**kwargs):
        del kwargs
        yield

    monkeypatch.setattr(lambda_function, "s3_write_lock", fake_lock)
    monkeypatch.setattr(lambda_function, "ensure_runtime_state", lambda **kwargs: None)

    def explode(**kwargs):
        del kwargs
        raise RuntimeError("agent exploded")

    monkeypatch.setattr(lambda_function, "invoke_habit_tracker_agent", explode)
    monkeypatch.setattr(
        lambda_function,
        "send_step_functions_task_failure",
        lambda *args, **kwargs: failure_payloads.append(kwargs),
    )

    with pytest.raises(RuntimeError, match="agent exploded"):
        lambda_function.lambda_handler(
            {
                "message": "hi",
                "thread_id": "thread-1",
                "bot_name": "habit-tracker",
                "telegram_user_id": "123",
                "telegram_chat_id": "456",
                "task_token": "token-1",
                "mode": "direct_reply",
            },
            None,
        )

    assert failure_payloads == [
        {
            "task_token": "token-1",
            "error": "RuntimeError",
            "cause": "agent exploded",
        }
    ]