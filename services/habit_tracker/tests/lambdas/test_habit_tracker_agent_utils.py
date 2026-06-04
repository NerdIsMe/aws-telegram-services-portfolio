from __future__ import annotations

import importlib
import sqlite3
import sys
from pathlib import Path

from botocore.exceptions import ClientError
import pytest

from services.habit_tracker.config import HABIT_TRACKER_LAMBDA_ROOT


LAMBDA_DIR = HABIT_TRACKER_LAMBDA_ROOT / "habit-tracker-agent"
if str(LAMBDA_DIR) not in sys.path:
    sys.path.insert(0, str(LAMBDA_DIR))


class FakeSecretsClient:
    def get_secret_value(self, SecretId: str) -> dict[str, str]:
        return {"SecretString": f'{{"habit_tracker_api_key": "secret-for-{SecretId}"}}'}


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

    def download_file(self, bucket: str, key: str, destination: str) -> None:
        del bucket
        path = Path(destination)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(self.storage[key])

    def head_object(self, Bucket: str, Key: str) -> dict[str, object]:
        del Bucket
        if Key not in self.storage:
            raise ClientError(
                {
                    "Error": {"Code": "404", "Message": "Not Found"},
                    "ResponseMetadata": {"HTTPStatusCode": 404},
                },
                "HeadObject",
            )
        return {"ContentLength": len(self.storage[Key])}

    def upload_file(self, source: str, bucket: str, key: str) -> None:
        del bucket
        self.storage[key] = Path(source).read_bytes()
        self.uploaded_keys.append(key)

    def get_paginator(self, name: str) -> FakePaginator:
        assert name == "list_objects_v2"
        return FakePaginator(self.storage)

    def get_object(self, Bucket: str, Key: str) -> dict[str, object]:
        del Bucket
        if Key not in self.storage:
            raise ClientError(
                {
                    "Error": {"Code": "NoSuchKey", "Message": "Not Found"},
                    "ResponseMetadata": {"HTTPStatusCode": 404},
                },
                "GetObject",
            )
        return {"Body": FakeBody(self.storage[Key])}

    def put_object(self, *, Bucket: str, Key: str, Body: bytes, ContentType: str) -> dict[str, object]:
        del Bucket, ContentType
        self.storage[Key] = Body
        self.put_keys.append(Key)
        return {}

    def delete_object(self, Bucket: str, Key: str) -> None:
        del Bucket
        self.deleted_keys.append(Key)
        self.storage.pop(Key, None)


def load_utils_module():
    sys.modules.pop("utils", None)
    return importlib.import_module("utils")


def build_sqlite_checkpoint_bytes(tmp_path: Path) -> bytes:
    checkpoint_path = tmp_path / "fixture-checkpoint.sqlite"
    connection = sqlite3.connect(checkpoint_path)
    try:
        connection.execute("CREATE TABLE checkpoints (id INTEGER PRIMARY KEY, value TEXT)")
        connection.execute("INSERT INTO checkpoints(value) VALUES ('checkpoint')")
        connection.commit()
    finally:
        connection.close()
    return checkpoint_path.read_bytes()


def test_load_google_api_key(load_utils_module=load_utils_module) -> None:
    utils = load_utils_module()

    assert (
        utils.load_google_api_key(FakeSecretsClient(), "my-telegram/gemini", "habit_tracker_api_key")
        == "secret-for-my-telegram/gemini"
    )


def test_runtime_sync_helpers(tmp_path: Path) -> None:
    fake_s3 = FakeS3Client(
        {
            "habit-tracker/checkpointer.sqlite": build_sqlite_checkpoint_bytes(tmp_path),
            "habit-tracker/system_prompts/INSTRUCTIONS.md": b"instructions",
            "habit-tracker/system_prompts/SOUL.md": b"soul",
        }
    )
    utils = load_utils_module()
    checkpoint_path = tmp_path / "checkpointer.sqlite"
    prompts_dir = tmp_path / "system_prompts"

    utils.ensure_runtime_state(
        s3_client=fake_s3,
        bucket_name="bucket",
        checkpoint_key="habit-tracker/checkpointer.sqlite",
        prompts_prefix="habit-tracker/system_prompts/",
        tmp_root=tmp_path,
        checkpoint_path=checkpoint_path,
        prompts_dir=prompts_dir,
    )
    utils.persist_runtime_state(
        fake_s3,
        "bucket",
        "habit-tracker/checkpointer.sqlite",
        checkpoint_path,
    )

    assert checkpoint_path.exists()
    assert (prompts_dir / "INSTRUCTIONS.md").exists()
    assert "habit-tracker/checkpointer.sqlite" in fake_s3.uploaded_keys


def test_runtime_sync_initializes_missing_checkpoint(tmp_path: Path) -> None:
    fake_s3 = FakeS3Client(
        {
            "habit-tracker/system_prompts/INSTRUCTIONS.md": b"instructions",
            "habit-tracker/system_prompts/SOUL.md": b"soul",
        }
    )
    utils = load_utils_module()
    checkpoint_path = tmp_path / "checkpointer.sqlite"
    prompts_dir = tmp_path / "system_prompts"

    utils.ensure_runtime_state(
        s3_client=fake_s3,
        bucket_name="bucket",
        checkpoint_key="habit-tracker/checkpointer.sqlite",
        prompts_prefix="habit-tracker/system_prompts/",
        tmp_root=tmp_path,
        checkpoint_path=checkpoint_path,
        prompts_dir=prompts_dir,
    )

    assert checkpoint_path.exists()
    assert checkpoint_path.read_bytes() == b""


def test_runtime_sync_refreshes_stale_local_state_from_s3(tmp_path: Path) -> None:
    fake_s3 = FakeS3Client(
        {
            "habit-tracker/checkpointer.sqlite": b"fresh-checkpoint",
            "habit-tracker/system_prompts/INSTRUCTIONS.md": b"instructions",
            "habit-tracker/system_prompts/SOUL.md": b"soul",
        }
    )
    utils = load_utils_module()
    checkpoint_path = tmp_path / "checkpointer.sqlite"
    checkpoint_path.write_bytes(b"stale-checkpoint")
    prompts_dir = tmp_path / "system_prompts"

    utils.ensure_runtime_state(
        s3_client=fake_s3,
        bucket_name="bucket",
        checkpoint_key="habit-tracker/checkpointer.sqlite",
        prompts_prefix="habit-tracker/system_prompts/",
        tmp_root=tmp_path,
        checkpoint_path=checkpoint_path,
        prompts_dir=prompts_dir,
    )

    assert checkpoint_path.read_bytes() == b"fresh-checkpoint"


def test_persist_runtime_state_vacuums_checkpoint_before_upload(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_s3 = FakeS3Client({})
    utils = load_utils_module()
    runtime = importlib.import_module("utils.runtime")
    checkpoint_path = tmp_path / "checkpointer.sqlite"
    checkpoint_path.write_bytes(build_sqlite_checkpoint_bytes(tmp_path))
    calls: list[tuple[str, Path]] = []

    def fake_vacuum_sqlite_database(database_path: Path) -> None:
        calls.append(("vacuum", database_path))

    monkeypatch.setattr(runtime, "vacuum_sqlite_database", fake_vacuum_sqlite_database)

    utils.persist_runtime_state(
        fake_s3,
        "bucket",
        "habit-tracker/checkpointer.sqlite",
        checkpoint_path,
    )

    assert calls == [("vacuum", checkpoint_path)]
    assert fake_s3.uploaded_keys[0] == "habit-tracker/checkpointer.sqlite"