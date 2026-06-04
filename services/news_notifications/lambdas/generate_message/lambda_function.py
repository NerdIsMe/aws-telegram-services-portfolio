from __future__ import annotations

from datetime import datetime
import json
import os
import re
from typing import Any
from zoneinfo import ZoneInfo

import boto3
from botocore.exceptions import ClientError
from google import genai
from google.genai import types

from models import GenerateNewsMessageRequest, NewsArticle
from prompts import system_prompt_template


REGION = os.getenv("AWS_REGION_OVERRIDE", "us-east-1")
BOT_DATA_BUCKET = os.getenv("BOT_DATA_BUCKET", "news-notification-data-local")
SECRET_NAME = os.getenv("GEMINI_SECRET_NAME", "my-telegram/gemini")
MODEL_ID = os.getenv("MODEL_ID", "gemini-3-flash-preview")
TIMEZONE_NAME = os.getenv("TIMEZONE_NAME", "Europe/Brussels")
LATEST_BROADCAST_KEY = "latest_broadcast.txt"
SOURCE_ID_PATTERN = re.compile(r"\[(?P<source_id>[A-Z]\d{3})\]")
ANCHOR_TAG_PATTERN = re.compile(r"<a\b[^>]*>(.*?)</a>", re.IGNORECASE | re.DOTALL)


def get_google_api_key() -> str:
    secrets_client = boto3.client("secretsmanager", region_name=REGION)
    secret_value = secrets_client.get_secret_value(SecretId=SECRET_NAME)
    secret_payload = json.loads(secret_value["SecretString"])
    api_key = secret_payload["api_key"]
    if not isinstance(api_key, str) or not api_key.strip():
        raise ValueError(f"Secret '{SECRET_NAME}' field 'api_key' must be a non-empty string")
    return api_key.strip()


def replace_source_ids_with_links(text: str, source_map: dict[str, NewsArticle]) -> str:
    def replacer(match: re.Match[str]) -> str:
        source_id = match.group("source_id")
        article = source_map.get(source_id)
        if article is None or not article.link:
            return match.group(0)
        return f'<a href="{article.link}">[{source_id}]</a>'

    return SOURCE_ID_PATTERN.sub(replacer, text)


def strip_anchor_tags(text: str) -> str:
    return ANCHOR_TAG_PATTERN.sub(r"\1", text)


def load_previous_broadcast(bot_name: str) -> str:
    s3_client = boto3.client("s3", region_name=REGION)
    try:
        response = s3_client.get_object(
            Bucket=BOT_DATA_BUCKET,
            Key=f"{bot_name}/{LATEST_BROADCAST_KEY}",
        )
    except ClientError as exc:
        error_code = exc.response.get("Error", {}).get("Code")
        if error_code in {"NoSuchKey", "404", "NotFound"}:
            return ""
        raise

    return response["Body"].read().decode("utf-8")


def save_latest_broadcast(bot_name: str, message: str) -> None:
    s3_client = boto3.client("s3", region_name=REGION)
    s3_client.put_object(
        Bucket=BOT_DATA_BUCKET,
        Key=f"{bot_name}/{LATEST_BROADCAST_KEY}",
        Body=message.encode("utf-8"),
        ContentType="text/plain; charset=utf-8",
    )


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    request = GenerateNewsMessageRequest.model_validate(event)
    source_map = request.build_source_map()
    previous_broadcast = strip_anchor_tags(load_previous_broadcast(request.bot_name))
    local_time_now = datetime.now(ZoneInfo(TIMEZONE_NAME)).strftime(
        "%Y-%m-%d %H:%M:%S %Z"
    )
    system_prompt = system_prompt_template.format(
        news_type=request.topic,
        language=request.output_language,
        headline_count=request.headline_count,
    )

    google_client = genai.Client(api_key=get_google_api_key())
    response = google_client.models.generate_content(
        model=MODEL_ID,
        config=types.GenerateContentConfig(
            system_instruction=system_prompt,
            thinking_config=types.ThinkingConfig(
                include_thoughts=False,
                thinking_level="medium",
            ),
        ),
        contents=[
            f"Local time now ({TIMEZONE_NAME}): {local_time_now}",
            request.build_prompt_content(previous_broadcast),
        ],
    )

    generated_message = replace_source_ids_with_links(response.text.strip(), source_map)
    save_latest_broadcast(request.bot_name, generated_message)

    return {
        "modelId": MODEL_ID,
        "generatedMessage": generated_message,
    }