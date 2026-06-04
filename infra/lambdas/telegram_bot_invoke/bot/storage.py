import json
from dataclasses import dataclass
from typing import Any

from bot.models import VerifiedUser


@dataclass(frozen=True)
class BotStorageConfig:
    bot_data_bucket: str
    whitelist_s3_key: str = "whitelist.json"
    verified_users_s3_key: str = "verified_users.json"
    bot_state_s3_key: str = "bot_state.json"


class BotStorage:
    def __init__(self, config: BotStorageConfig) -> None:
        self.config = config

    def load_s3_json_records(self, object_key: str) -> list[dict[str, Any]]:
        import boto3
        from botocore.exceptions import ClientError

        client = boto3.client("s3")

        try:
            response = client.get_object(Bucket=self.config.bot_data_bucket, Key=object_key)
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") in {"NoSuchKey", "404"}:
                return []
            raise

        payload = response["Body"].read().decode("utf-8")
        if not payload.strip():
            return []
        return json.loads(payload)

    def save_s3_json_records(self, object_key: str, records: list[dict[str, Any]]) -> None:
        import boto3

        client = boto3.client("s3")
        client.put_object(
            Bucket=self.config.bot_data_bucket,
            Key=object_key,
            Body=json.dumps(records, indent=2, ensure_ascii=False).encode("utf-8"),
            ContentType="application/json",
        )

    def load_s3_json_object(self, object_key: str) -> dict[str, Any]:
        import boto3
        from botocore.exceptions import ClientError

        client = boto3.client("s3")

        try:
            response = client.get_object(Bucket=self.config.bot_data_bucket, Key=object_key)
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") in {"NoSuchKey", "404"}:
                return {}
            raise

        payload = response["Body"].read().decode("utf-8")
        if not payload.strip():
            return {}
        return json.loads(payload)

    def save_s3_json_object(self, object_key: str, payload: dict[str, Any]) -> None:
        import boto3

        client = boto3.client("s3")
        client.put_object(
            Bucket=self.config.bot_data_bucket,
            Key=object_key,
            Body=json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8"),
            ContentType="application/json",
        )

    def read_records(self, object_key: str) -> list[dict[str, Any]]:
        return self.load_s3_json_records(object_key)

    def write_records(self, object_key: str, records: list[dict[str, Any]]) -> None:
        self.save_s3_json_records(object_key, records)

    def read_object(self, object_key: str) -> dict[str, Any]:
        return self.load_s3_json_object(object_key)

    def write_object(self, object_key: str, payload: dict[str, Any]) -> None:
        self.save_s3_json_object(object_key, payload)

    def get_whitelist_lookup(self) -> dict[str, dict[str, Any]]:
        whitelist_entries = self.read_records(self.config.whitelist_s3_key)
        return {
            normalize_phone_number(entry["phone_number"]): entry
            for entry in whitelist_entries
            if entry.get("phone_number")
        }

    def upsert_verified_user(self, verified_user: VerifiedUser) -> None:
        verified_user_data = verified_user.model_dump()
        existing_users = self.read_records(self.config.verified_users_s3_key)
        existing_by_telegram_id = {
            str(user["telegram_user_id"]): user
            for user in existing_users
            if user.get("telegram_user_id") is not None
        }
        existing_record = existing_by_telegram_id.get(str(verified_user_data["telegram_user_id"]), {})
        merged_record = {
            **existing_record,
            **verified_user_data,
            "created_at": existing_record.get("created_at", verified_user_data["verified_at"]),
            "last_verified_at": verified_user_data["verified_at"],
            "is_verified": True,
            "can_receive_messages": True,
        }
        existing_by_telegram_id[str(verified_user_data["telegram_user_id"])] = merged_record
        self.write_records(self.config.verified_users_s3_key, list(existing_by_telegram_id.values()))

    def get_verified_users(self) -> list[VerifiedUser]:
        return [
            VerifiedUser(**record)
            for record in self.read_records(self.config.verified_users_s3_key)
        ]

    def get_active_verified_users(self) -> list[VerifiedUser]:
        return [
            user for user in self.get_verified_users()
            if user.is_verified and user.can_receive_messages and user.telegram_chat_id
        ]

    def get_next_update_offset(self) -> int | None:
        payload = self.read_object(self.config.bot_state_s3_key)
        offset = payload.get("next_update_offset")
        if isinstance(offset, int):
            return offset
        return None

    def set_next_update_offset(self, offset: int) -> None:
        payload = self.read_object(self.config.bot_state_s3_key)
        payload["next_update_offset"] = offset
        self.write_object(self.config.bot_state_s3_key, payload)


def build_storage(*, bot_data_bucket: str, bot_name: str) -> BotStorage:
    bot_folder = f"{bot_name}/bot"
    return BotStorage(
        BotStorageConfig(
            bot_data_bucket=bot_data_bucket,
            whitelist_s3_key=f"{bot_folder}/whitelist.json",
            verified_users_s3_key=f"{bot_folder}/verified_users.json",
            bot_state_s3_key=f"{bot_folder}/bot_state.json",
        )
    )


def normalize_phone_number(phone_number: str) -> str:
    return "".join(character for character in phone_number if character.isdigit())