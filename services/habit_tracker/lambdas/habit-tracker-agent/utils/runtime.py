from __future__ import annotations

import json
import logging
from pathlib import Path
import sqlite3
from typing import Any

from botocore.exceptions import ClientError

LOGGER = logging.getLogger(__name__)


def load_google_api_key(secrets_client: Any, secret_name: str, secret_key: str) -> str:
    """Loads the Google API key from Secrets Manager."""
    response = secrets_client.get_secret_value(SecretId=secret_name)
    secret_string = response.get("SecretString")
    if secret_string is None:
        raise ValueError("Secrets Manager response did not include SecretString")
    secret_payload = json.loads(secret_string)
    api_key = secret_payload[secret_key]
    if not isinstance(api_key, str) or not api_key.strip():
        raise ValueError("Resolved Google API key is empty")
    return api_key


def list_s3_keys(s3_client: Any, bucket_name: str, s3_prefix: str) -> list[str]:
    """Lists S3 object keys under a prefix."""
    paginator = s3_client.get_paginator("list_objects_v2")
    keys: list[str] = []
    for page in paginator.paginate(Bucket=bucket_name, Prefix=s3_prefix):
        for content in page.get("Contents", []):
            keys.append(str(content["Key"]))
    return keys


def download_file(s3_client: Any, bucket_name: str, s3_key: str, destination: Path) -> None:
    """Downloads an S3 object to a local path."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    s3_client.download_file(bucket_name, s3_key, str(destination))


def checkpoint_exists(s3_client: Any, bucket_name: str, checkpoint_key: str) -> bool:
    """Checks whether the checkpoint object exists in S3."""
    try:
        s3_client.head_object(Bucket=bucket_name, Key=checkpoint_key)
    except ClientError as exc:
        error_code = exc.response.get("Error", {}).get("Code")
        status_code = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
        if error_code in {"404", "NoSuchKey", "NotFound"} or status_code == 404:
            return False
        raise
    return True


def download_prefix(
    s3_client: Any,
    bucket_name: str,
    s3_prefix: str,
    destination_dir: Path,
) -> None:
    """Downloads all files from an S3 prefix into a local directory."""
    destination_dir.mkdir(parents=True, exist_ok=True)
    for s3_key in list_s3_keys(s3_client, bucket_name, s3_prefix):
        relative_path = Path(s3_key[len(s3_prefix) :])
        if not relative_path.name:
            continue
        download_file(s3_client, bucket_name, s3_key, destination_dir / relative_path)


def upload_file(s3_client: Any, bucket_name: str, source: Path, s3_key: str) -> None:
    """Uploads a local file to S3."""
    s3_client.upload_file(str(source), bucket_name, s3_key)


def vacuum_sqlite_database(database_path: Path) -> None:
    """Rewrites the SQLite file so the persisted checkpoint is physically compacted."""
    connection = sqlite3.connect(database_path)
    try:
        connection.isolation_level = None
        connection.execute("VACUUM")
    finally:
        connection.close()


def prompt_files_exist(prompts_dir: Path) -> bool:
    """Checks whether the local prompt cache is complete."""
    return (prompts_dir / "INSTRUCTIONS.md").exists() and (prompts_dir / "SOUL.md").exists()


def warm_prompt_cache(
    s3_client: Any,
    bucket_name: str,
    prompts_prefix: str,
    tmp_root: Path,
    prompts_dir: Path,
) -> None:
    """Downloads prompt files during cold start when not already cached."""
    tmp_root.mkdir(parents=True, exist_ok=True)
    prompts_dir.mkdir(parents=True, exist_ok=True)
    if not prompt_files_exist(prompts_dir):
        download_prefix(s3_client, bucket_name, prompts_prefix, prompts_dir)


def ensure_runtime_state(
    *,
    s3_client: Any,
    bucket_name: str,
    checkpoint_key: str,
    prompts_prefix: str,
    tmp_root: Path,
    checkpoint_path: Path,
    prompts_dir: Path,
) -> None:
    """Ensures the Lambda working tree exists locally."""
    tmp_root.mkdir(parents=True, exist_ok=True)
    prompts_dir.mkdir(parents=True, exist_ok=True)
    if not prompt_files_exist(prompts_dir):
        download_prefix(s3_client, bucket_name, prompts_prefix, prompts_dir)
    if checkpoint_exists(s3_client, bucket_name, checkpoint_key):
        download_file(s3_client, bucket_name, checkpoint_key, checkpoint_path)
    else:
        checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
        checkpoint_path.touch()


def persist_runtime_state(
    s3_client: Any,
    bucket_name: str,
    checkpoint_key: str,
    checkpoint_path: Path,
) -> None:
    """Uploads the mutable runtime state back to S3."""
    vacuum_sqlite_database(checkpoint_path)
    upload_file(s3_client, bucket_name, checkpoint_path, checkpoint_key)


def send_step_functions_task_success(
    stepfunctions_client: Any,
    *,
    task_token: str,
    output: dict[str, Any],
) -> None:
    """Completes a Step Functions callback task with structured JSON output."""
    stepfunctions_client.send_task_success(
        taskToken=task_token,
        output=json.dumps(output),
    )


def send_step_functions_task_failure(
    stepfunctions_client: Any,
    *,
    task_token: str,
    error: str,
    cause: str,
) -> None:
    """Fails a Step Functions callback task."""
    stepfunctions_client.send_task_failure(
        taskToken=task_token,
        error=error,
        cause=cause,
    )