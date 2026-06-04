from __future__ import annotations

import json
import logging
import os

import boto3
import requests

WEBHOOK_URL = os.environ["WEBHOOK_URL"]
TELEGRAM_BOTS_SECRET_NAME = os.environ["TELEGRAM_BOTS_SECRET_NAME"]
TELEGRAM_BOT_KEY = os.environ["TELEGRAM_BOT_KEY"]

logger = logging.getLogger()
logger.setLevel(logging.INFO)

SECRETS_CLIENT = boto3.client("secretsmanager")


def lambda_handler(event, context):
    secret_value = SECRETS_CLIENT.get_secret_value(SecretId=TELEGRAM_BOTS_SECRET_NAME)
    bot_token = json.loads(secret_value["SecretString"])[TELEGRAM_BOT_KEY]

    response = requests.post(
        f"https://api.telegram.org/bot{bot_token}/setWebhook",
        json={"url": WEBHOOK_URL},
        timeout=10,
    )
    response.raise_for_status()
    result = response.json()

    if not result.get("ok"):
        raise RuntimeError(f"Telegram setWebhook failed: {result}")

    logger.info("Telegram webhook set: %s", result)
    return result
