from __future__ import annotations

import importlib
import importlib.util
import json
import logging
import sqlite3
import sys
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType
from types import SimpleNamespace

import pytest

from langchain.messages import AIMessage
from langchain.messages import HumanMessage
from langchain.messages import SystemMessage

from services.habit_tracker.config import HABIT_TRACKER_LAMBDA_ROOT


LAMBDA_DIR = HABIT_TRACKER_LAMBDA_ROOT / "habit-tracker-agent"
if str(LAMBDA_DIR) not in sys.path:
    sys.path.insert(0, str(LAMBDA_DIR))


class FakePaginator:
    def __init__(self, storage: dict[str, bytes]) -> None:
        self.storage = storage

    def paginate(self, Bucket: str, Prefix: str):
        del Bucket
        yield {"Contents": [{"Key": key} for key in sorted(self.storage) if key.startswith(Prefix)]}


class FakeBody:
    def __init__(self, payload: bytes) -> None:
        self.payload = payload

    def read(self) -> bytes:
        return self.payload


class FakeS3Client:
    def __init__(self, storage: dict[str, bytes]) -> None:
        self.storage = dict(storage)
        self.deleted_keys: list[str] = []
        self.uploaded_keys: list[str] = []
        self.put_keys: list[str] = []

    def head_object(self, Bucket: str, Key: str) -> dict[str, object]:
        del Bucket
        if Key not in self.storage:
            raise FileNotFoundError(Key)
        return {"Key": Key}

    def download_file(self, bucket: str, key: str, destination: str) -> None:
        del bucket
        path = Path(destination)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(self.storage[key])

    def upload_file(self, source: str, bucket: str, key: str) -> None:
        del bucket
        self.storage[key] = Path(source).read_bytes()
        self.uploaded_keys.append(key)

    def get_object(self, Bucket: str, Key: str) -> dict[str, object]:
        del Bucket
        if Key not in self.storage:
            raise FileNotFoundError(Key)
        return {"Body": FakeBody(self.storage[Key])}

    def put_object(self, *, Bucket: str, Key: str, Body: bytes, ContentType: str) -> dict[str, object]:
        del Bucket, ContentType
        self.storage[Key] = Body
        self.put_keys.append(Key)
        return {}

    def get_paginator(self, name: str) -> FakePaginator:
        assert name == "list_objects_v2"
        return FakePaginator(self.storage)

    def delete_object(self, Bucket: str, Key: str) -> None:
        del Bucket
        self.deleted_keys.append(Key)
        self.storage.pop(Key, None)


class FakeSecretsClient:
    def get_secret_value(self, SecretId: str) -> dict[str, str]:
        return {"SecretString": json.dumps({"habit_tracker_api_key": "secret"})}


class FakeSession:
    def __init__(self, s3_client: FakeS3Client) -> None:
        self.s3_client = s3_client

    def client(self, service_name: str) -> object:
        if service_name == "s3":
            return self.s3_client
        if service_name == "secretsmanager":
            return FakeSecretsClient()
        raise AssertionError(f"Unexpected service name: {service_name}")


def build_fake_boto3_module(s3_client: FakeS3Client) -> ModuleType:
    fake_boto3 = ModuleType("boto3")
    fake_boto3.session = SimpleNamespace(Session=lambda: FakeSession(s3_client))
    return fake_boto3


def build_sqlite_checkpoint_bytes(tmp_path: Path) -> bytes:
    checkpoint_path = tmp_path / "seed-checkpointer.sqlite"
    connection = sqlite3.connect(checkpoint_path)
    try:
        connection.execute("CREATE TABLE checkpoints (id INTEGER PRIMARY KEY)")
        connection.commit()
    finally:
        connection.close()
    return checkpoint_path.read_bytes()


class FakeModel:
    _llm_type = "test-chat-model"


class FakeAgent:
    def __init__(self, backend: object) -> None:
        self.backend = backend
        self.last_config: dict[str, object] | None = None
        self.checkpointer = SimpleNamespace(delete_thread=lambda thread_id: thread_id)

    def invoke(self, message_payload: dict[str, object], config: dict[str, object]) -> dict[str, list[SimpleNamespace]]:
        del message_payload
        self.last_config = config
        self.backend.write("/conversation_history/latest.md", "updated")
        return {"messages": [SimpleNamespace(content=[{"text": "tracker response"}])]}

    def get_state(self, config: dict[str, object]) -> SimpleNamespace:
        return SimpleNamespace(values={"config": config})

    def update_state(self, config: dict[str, object], values: dict[str, object]) -> None:
        del config, values


@contextmanager
def fake_sqlite_saver(conn_string: str):
    Path(conn_string).touch()
    yield object()


def load_modules(monkeypatch: pytest.MonkeyPatch, s3_client: FakeS3Client):
    monkeypatch.setenv("S3_BUCKET_NAME", "bucket")
    monkeypatch.setenv("S3_PREFIX", "habit-tracker/")
    monkeypatch.setenv("SECRETS_MANAGER_SECRET_NAME", "my-telegram/gemini")
    monkeypatch.setenv("SECRETS_MANAGER_SECRET_KEY", "habit_tracker_api_key")
    monkeypatch.setenv("GOOGLE_MODEL_ID", "gemini-3.1-flash-lite-preview")
    monkeypatch.setenv("GOOGLE_MODEL_INPUT_COST_PER_MILLION", "0.25")
    monkeypatch.setenv("GOOGLE_MODEL_CACHED_INPUT_COST_PER_MILLION", "0.025")
    monkeypatch.setenv("GOOGLE_MODEL_OUTPUT_COST_PER_MILLION", "1.5")
    monkeypatch.setenv("SHARED_THREAD_ID", "jerome-habit-tracker-2")
    monkeypatch.setitem(sys.modules, "boto3", build_fake_boto3_module(s3_client))
    sys.modules.pop("habit_tracker_agent_test_utils", None)
    sys.modules.pop("habit_tracker_agent_runtime", None)
    sys.modules.pop("habit_tracker_agent_runtime.agent", None)
    sys.modules.pop("habit_tracker_agent_runtime.tools", None)
    utils_spec = importlib.util.spec_from_file_location(
        "habit_tracker_agent_test_utils",
        LAMBDA_DIR / "utils" / "__init__.py",
        submodule_search_locations=[str(LAMBDA_DIR / "utils")],
    )
    if utils_spec is None or utils_spec.loader is None:
        raise AssertionError("Failed to build module spec for habit_tracker_agent utils")
    utils = importlib.util.module_from_spec(utils_spec)
    sys.modules["habit_tracker_agent_test_utils"] = utils
    utils_spec.loader.exec_module(utils)
    deep_agent = importlib.import_module("habit_tracker_agent_runtime.agent")
    return utils, deep_agent


def test_invoke_habit_tracker_agent_syncs_and_returns_text(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    checkpoint_bytes = build_sqlite_checkpoint_bytes(tmp_path)
    fake_s3 = FakeS3Client(
        {
            "habit-tracker/checkpointer.sqlite": checkpoint_bytes,
            "habit-tracker/agent_backend/MEMORY.md": b"memory",
            "habit-tracker/agent_backend/history_achievement.md": b"history",
            "habit-tracker/system_prompts/INSTRUCTIONS.md": b"instructions",
            "habit-tracker/system_prompts/SOUL.md": b"soul",
        }
    )
    utils, deep_agent = load_modules(monkeypatch, fake_s3)
    monkeypatch.setattr(deep_agent, "ChatGoogleGenerativeAI", lambda **kwargs: FakeModel())
    profile_calls: list[dict[str, object]] = []
    monkeypatch.setattr(
        deep_agent,
        "ensure_habit_tracker_harness_profile",
        lambda **kwargs: profile_calls.append(kwargs) or "google_genai:gemini-3.1-flash-lite-preview",
    )
    create_calls: list[dict[str, object]] = []
    monkeypatch.setattr(
        deep_agent,
        "create_deep_agent",
        lambda **kwargs: create_calls.append(kwargs) or FakeAgent(kwargs["backend"]),
    )
    monkeypatch.setattr(deep_agent.SqliteSaver, "from_conn_string", fake_sqlite_saver)
    callback_texts: list[str] = []

    utils.ensure_runtime_state(
        s3_client=fake_s3,
        bucket_name="bucket",
        checkpoint_key="habit-tracker/checkpointer.sqlite",
        prompts_prefix="habit-tracker/system_prompts/",
        tmp_root=tmp_path,
        checkpoint_path=tmp_path / "checkpointer.sqlite",
        prompts_dir=tmp_path / "system_prompts",
    )
    response_text = deep_agent.invoke_habit_tracker_agent(
        message="hello",
        google_api_key="secret",
        google_model_id="gemini-3.1-flash-lite-preview",
        thread_id="telegram-chat-8349171344",
        default_timezone="Europe/Brussels",
        s3_client=fake_s3,
        bucket_name="bucket",
        agent_backend_prefix="habit-tracker/agent_backend/",
        checkpoint_path=tmp_path / "checkpointer.sqlite",
        prompts_dir=tmp_path / "system_prompts",
        on_response_ready=callback_texts.append,
    )
    utils.persist_runtime_state(
        fake_s3,
        "bucket",
        "habit-tracker/checkpointer.sqlite",
        tmp_path / "checkpointer.sqlite",
    )

    assert response_text == "tracker response"
    assert callback_texts == ["tracker response"]
    assert len(create_calls) == 1
    assert profile_calls == [
        {
            "model_id": "gemini-3.1-flash-lite-preview",
            "summarization_model": profile_calls[0]["summarization_model"],
            "backend": profile_calls[0]["backend"],
        }
    ]
    assert profile_calls[0]["summarization_model"].__class__ is FakeModel
    assert profile_calls[0]["backend"] is create_calls[0]["backend"]
    assert "middleware" not in create_calls[0]
    assert "tools" not in create_calls[0]
    assert "habit-tracker/checkpointer.sqlite" in fake_s3.uploaded_keys
    assert fake_s3.storage["habit-tracker/agent_backend/conversation_history/latest.md"] == b"updated"
    assert "habit-tracker/agent_backend/conversation_history/latest.md" in fake_s3.put_keys


def test_extract_response_text_handles_string_and_blocks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, deep_agent = load_modules(monkeypatch, FakeS3Client({}))

    assert deep_agent.extract_response_text({"messages": [SimpleNamespace(content="ok")]}) == "ok"
    assert (
        deep_agent.extract_response_text(
            {"messages": [SimpleNamespace(content=[{"text": "a"}, {"text": "b"}])]}
        )
        == "a\nb"
    )


def test_format_message_usage_calculates_costs(monkeypatch: pytest.MonkeyPatch) -> None:
    _, deep_agent = load_modules(monkeypatch, FakeS3Client({}))
    supporting = importlib.import_module("habit_tracker_agent_runtime.supporting")

    usage_summary = supporting.format_message_usage(
        {
            "usage_metadata": {
                "input_tokens": 1000,
                "output_tokens": 500,
                "total_tokens": 1500,
                "input_token_details": {"cache_read": 100},
                "output_token_details": {"reasoning": 50},
            }
        },
        input_cost_per_million=0.25,
        cached_input_cost_per_million=0.025,
        output_cost_per_million=1.5,
    )

    assert usage_summary == {
        "total_tokens": 1500,
        "input_tokens": 1000,
        "cached_input_tokens": 100,
        "non_cached_input_tokens": 900,
        "output_tokens": 500,
        "reasoning_tokens": 50,
        "total_cost": pytest.approx(0.0009775),
    }


def test_ensure_habit_tracker_harness_profile_excludes_unwanted_tools(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    summarization = importlib.import_module("habit_tracker_agent_runtime.summarization")
    registrations: list[tuple[str, object]] = []
    middleware_instances: list[object] = []

    class FakeSummarizationMiddleware:
        def __init__(self, **kwargs: object) -> None:
            self.kwargs = kwargs
            middleware_instances.append(self)

    monkeypatch.setattr(
        summarization,
        "SummarizationMiddleware",
        FakeSummarizationMiddleware,
    )
    monkeypatch.setattr(
        summarization,
        "register_harness_profile",
        lambda profile_key, profile: registrations.append((profile_key, profile)),
    )
    summarization._REGISTERED_PROFILE_KEYS.clear()
    summarization._PROFILE_STATE.clear()

    profile_key = summarization.ensure_habit_tracker_harness_profile(
        model_id="gemini-3.1-flash-lite-preview",
        summarization_model=FakeModel(),
        backend=object(),
    )

    assert profile_key == "google_genai:gemini-3.1-flash-lite-preview"
    assert len(registrations) == 1
    registered_key, profile = registrations[0]
    assert registered_key == profile_key
    assert profile.excluded_tools == summarization.EXCLUDED_TOOLS
    assert profile.excluded_middleware == summarization.EXCLUDED_MIDDLEWARE

    middleware = profile.materialize_extra_middleware()
    assert len(middleware_instances) == 1
    assert middleware_instances[0].kwargs["model"].__class__ is FakeModel
    assert middleware_instances[0].kwargs["trigger"] == summarization.DEFAULT_TRIGGER
    assert middleware_instances[0].kwargs["keep"] == summarization.DEFAULT_KEEP
    assert middleware == [middleware_instances[0]]


def test_summarize_token_usage_only_counts_latest_human_turn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, deep_agent = load_modules(monkeypatch, FakeS3Client({}))
    supporting = importlib.import_module("habit_tracker_agent_runtime.supporting")

    messages = [
        HumanMessage(content="old turn"),
        AIMessage(
            content="old reply",
            usage_metadata={
                "input_tokens": 1000,
                "output_tokens": 500,
                "total_tokens": 1500,
                "input_token_details": {"cache_read": 100},
                "output_token_details": {"reasoning": 50},
            },
        ),
        SystemMessage(content="system prompt"),
        HumanMessage(content="latest turn"),
        AIMessage(
            content="latest reply",
            usage_metadata={
                "input_tokens": 300,
                "output_tokens": 200,
                "total_tokens": 500,
                "input_token_details": {"cache_read": 50},
                "output_token_details": {"reasoning": 25},
            },
        ),
    ]

    usage_summary = supporting.summarize_token_usage(
        messages,
        input_cost_per_million=0.25,
        cached_input_cost_per_million=0.025,
        output_cost_per_million=1.5,
    )

    assert usage_summary == {
        "message_count": 2,
        "messages_with_usage": 1,
        "total_tokens": 500,
        "input_tokens": 300,
        "cached_input_tokens": 50,
        "non_cached_input_tokens": 250,
        "output_tokens": 200,
        "reasoning_tokens": 25,
        "total_cost": pytest.approx(0.00036375),
    }


def test_log_message_trace_only_logs_latest_human_turn(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _, deep_agent = load_modules(monkeypatch, FakeS3Client({}))
    supporting = importlib.import_module("habit_tracker_agent_runtime.supporting")

    messages = [
        HumanMessage(content="old turn"),
        AIMessage(content="old reply"),
        HumanMessage(content="latest turn"),
        SystemMessage(content="system prompt"),
        AIMessage(
            content="latest reply",
            usage_metadata={
                "input_tokens": 300,
                "output_tokens": 200,
                "total_tokens": 500,
                "input_token_details": {"cache_read": 50},
                "output_token_details": {"reasoning": 25},
            },
        ),
    ]

    with caplog.at_level(logging.INFO, logger=supporting.LOGGER.name):
        supporting.log_message_trace(
            messages,
            input_cost_per_million=0.25,
            cached_input_cost_per_million=0.025,
            output_cost_per_million=1.5,
        )

    assert "Latest Turn Message Trace:" in caplog.text
    assert "old turn" not in caplog.text
    assert "old reply" not in caplog.text
    assert "system prompt" in caplog.text
    assert "latest turn" in caplog.text
    assert "latest reply" in caplog.text