import os
from dataclasses import dataclass
from pathlib import Path

import aws_cdk as cdk


REPO_ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class DeploymentConfig:
    account: str | None
    region: str
    telegram_bot_data_bucket_name: str
    gemini_secret_name: str
    telegram_bots_secret_name: str

    @property
    def environment(self) -> cdk.Environment:
        return cdk.Environment(account=self.account, region=self.region)


def load_deployment_config() -> DeploymentConfig:
    account = os.getenv("CDK_DEFAULT_ACCOUNT")
    region = "us-east-1"
    bucket_suffix = f"{account}-{region}-an"
    default_telegram_bucket_name = f"my-telegram-bots-{bucket_suffix}"
    telegram_bot_data_bucket_name = os.getenv(
        "TELEGRAM_BOT_DATA_BUCKET_NAME",
        os.getenv("BOT_DATA_BUCKET_NAME", default_telegram_bucket_name),
    )
    gemini_secret_name = os.getenv("GEMINI_SECRET_NAME", "my-telegram/gemini")
    telegram_bots_secret_name = os.getenv("TELEGRAM_BOTS_SECRET_NAME", "my-telegram/bots")

    return DeploymentConfig(
        account=account,
        region=region,
        telegram_bot_data_bucket_name=telegram_bot_data_bucket_name,
        gemini_secret_name=gemini_secret_name,
        telegram_bots_secret_name=telegram_bots_secret_name,
    )