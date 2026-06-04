from __future__ import annotations
from typing import Any
import json
import os
from datetime import datetime
from zoneinfo import ZoneInfo

import boto3
from google import genai
from google.genai import types

from models import GenerateMessageRequest
from prompts import system_prompt


REGION = os.getenv("AWS_REGION_OVERRIDE", "us-east-1")
SECRET_NAME = os.getenv("GEMINI_SECRET_NAME", "my-telegram/gemini")
MODEL_ID = os.getenv("MODEL_ID", "gemini-3-flash-preview")

def get_google_api_key() -> str:
    secrets_client = boto3.client("secretsmanager", region_name=REGION)
    secret_value = secrets_client.get_secret_value(SecretId=SECRET_NAME)
    secret_payload = json.loads(secret_value["SecretString"])
    api_key = secret_payload["api_key"]
    if not isinstance(api_key, str) or not api_key.strip():
        raise ValueError(f"Secret '{SECRET_NAME}' field 'api_key' must be a non-empty string")
    return api_key.strip()


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    request = GenerateMessageRequest.model_validate(event)
    prompt_content = request.build_prompt_content()
    date_today = datetime.now(ZoneInfo(request.timezone)).strftime("%Y-%m-%d")

    google_client = genai.Client(api_key=get_google_api_key())
    response = google_client.models.generate_content(
        model=MODEL_ID,
        config=types.GenerateContentConfig(
            system_instruction=system_prompt,
            thinking_config=types.ThinkingConfig(
                include_thoughts=False,
                thinking_level="high",
            ),
        ),
        contents=[f"Date Today: {date_today}\n{prompt_content}"],
    )

    return {
        "modelId": MODEL_ID,
        "referenceDate": date_today,
        "generatedMessage": response.text,
    }





