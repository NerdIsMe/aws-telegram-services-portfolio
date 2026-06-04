from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
from typing import Any

from botocore.exceptions import ClientError


class AgentBusyError(RuntimeError):
    """Raised when another agent invocation still holds the write lock."""


@contextmanager
def s3_write_lock(
    *,
    s3_client: Any,
    bucket_name: str,
    lock_key: str,
    expiry_seconds: int,
):
    """Acquires an expiring write lock stored in S3 or raises when still active."""
    owner_id = _acquire_s3_write_lock(
        s3_client=s3_client,
        bucket_name=bucket_name,
        lock_key=lock_key,
        expiry_seconds=expiry_seconds,
    )
    try:
        yield
    finally:
        _release_s3_write_lock(
            s3_client=s3_client,
            bucket_name=bucket_name,
            lock_key=lock_key,
            owner_id=owner_id,
        )


def _acquire_s3_write_lock(
    *,
    s3_client: Any,
    bucket_name: str,
    lock_key: str,
    expiry_seconds: int,
) -> str:
    owner_id = datetime.now(timezone.utc).isoformat()
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=expiry_seconds)
    body = json.dumps(
        {
            "owner_id": owner_id,
            "expires_at": expires_at.isoformat(),
        }
    )
    try:
        s3_client.put_object(
            Bucket=bucket_name,
            Key=lock_key,
            Body=body.encode("utf-8"),
            ContentType="application/json",
            IfNoneMatch="*",
        )
        return owner_id
    except ClientError as exc:
        if not _is_error_code(exc, "PreconditionFailed"):
            raise

    existing_lock = _read_s3_lock(
        s3_client=s3_client,
        bucket_name=bucket_name,
        lock_key=lock_key,
    )
    now = datetime.now(timezone.utc)
    if existing_lock is not None and existing_lock["expires_at"] > now:
        raise AgentBusyError(f"Active write lock found at s3://{bucket_name}/{lock_key}")

    s3_client.delete_object(Bucket=bucket_name, Key=lock_key)
    s3_client.put_object(
        Bucket=bucket_name,
        Key=lock_key,
        Body=body.encode("utf-8"),
        ContentType="application/json",
        IfNoneMatch="*",
    )
    return owner_id


def _release_s3_write_lock(
    *,
    s3_client: Any,
    bucket_name: str,
    lock_key: str,
    owner_id: str,
) -> None:
    existing_lock = _read_s3_lock(
        s3_client=s3_client,
        bucket_name=bucket_name,
        lock_key=lock_key,
    )
    if existing_lock is None:
        return
    if existing_lock.get("owner_id") != owner_id:
        return
    s3_client.delete_object(Bucket=bucket_name, Key=lock_key)


def _read_s3_lock(
    *,
    s3_client: Any,
    bucket_name: str,
    lock_key: str,
) -> dict[str, Any] | None:
    try:
        response = s3_client.get_object(Bucket=bucket_name, Key=lock_key)
    except ClientError as exc:
        if _is_error_code(exc, "NoSuchKey"):
            return None
        raise

    payload = json.loads(response["Body"].read().decode("utf-8"))
    expires_at = datetime.fromisoformat(str(payload["expires_at"]))
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    return {
        "owner_id": str(payload["owner_id"]),
        "expires_at": expires_at,
    }


def _is_error_code(error: ClientError, expected_code: str) -> bool:
    return error.response.get("Error", {}).get("Code") == expected_code