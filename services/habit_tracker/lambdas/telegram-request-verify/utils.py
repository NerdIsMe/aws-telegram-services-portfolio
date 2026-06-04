from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any


def load_personal_account(
    *,
    s3_client: Any,
    bucket_name: str,
    object_key: str,
) -> Mapping[str, str | None]:
    response = s3_client.get_object(
        Bucket=bucket_name,
        Key=object_key,
    )
    payload = json.loads(response["Body"].read().decode("utf-8"))
    return normalize_personal_account(payload)


def normalize_personal_account(payload: Any) -> Mapping[str, str | None]:
    if isinstance(payload, Sequence) and not isinstance(payload, (str, bytes, bytearray)):
        if len(payload) != 1:
            raise ValueError("personal_account.json must contain exactly one account")
        payload = payload[0]

    if not isinstance(payload, Mapping):
        raise ValueError("personal_account.json must contain a JSON object")

    return {
        "telegram_user_id": read_account_field(
            payload,
            "telegram_user_id",
            ("telegram_user_id", "telegramUserId", "user_id", "userId"),
        ),
        "telegram_chat_id": read_optional_account_field(
            payload,
            "telegram_chat_id",
            ("telegram_chat_id", "telegramChatId", "chat_id", "chatId"),
        ),
    }


def read_account_field(
    payload: Mapping[str, Any],
    field_name: str,
    candidate_keys: Sequence[str],
) -> str:
    for key in candidate_keys:
        value = payload.get(key)
        if value is None:
            continue
        return normalize_non_empty_string(value, field_name)

    raise ValueError(f"personal_account.json is missing {field_name}")


def read_optional_account_field(
    payload: Mapping[str, Any],
    field_name: str,
    candidate_keys: Sequence[str],
) -> str | None:
    for key in candidate_keys:
        value = payload.get(key)
        if value is None:
            continue
        return normalize_non_empty_string(value, field_name)

    return None


def normalize_non_empty_string(value: Any, field_name: str) -> str:
    normalized = str(value).strip()
    if not normalized:
        raise ValueError(f"{field_name} must not be empty")
    return normalized