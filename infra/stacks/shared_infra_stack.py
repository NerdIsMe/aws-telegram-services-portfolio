from aws_cdk import aws_lambda as _lambda, aws_s3 as s3, aws_secretsmanager as secretsmanager
from aws_cdk import Stack
from constructs import Construct

from infra.config import DeploymentConfig
from infra.constructs.telegram_bot import TelegramBotConstruct


class SharedInfraStack(Stack):
    """Provision shared resources and shared Telegram bot infrastructure."""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        deployment_config: DeploymentConfig,
        **kwargs,
    ) -> None:
        """Initialize shared resource ownership and external imports for the app."""

        super().__init__(scope, construct_id, **kwargs)

        self.telegram_bot_data_bucket = s3.Bucket.from_bucket_name(
            self,
            "TelegramBotDataBucket",
            deployment_config.telegram_bot_data_bucket_name,
        )
        self.gemini_secret = secretsmanager.Secret.from_secret_name_v2(
            self,
            "GeminiSecret",
            deployment_config.gemini_secret_name,
        )
        self.telegram_bots_secret = secretsmanager.Secret.from_secret_name_v2(
            self,
            "TelegramBotsSecret",
            deployment_config.telegram_bots_secret_name,
        )

        telegram_bot = TelegramBotConstruct(
            self,
            "TelegramBot",
            bot_data_bucket=self.telegram_bot_data_bucket,
            telegram_bots_secret=self.telegram_bots_secret,
            region=deployment_config.region,
        )
        self.telegram_bot_lambda: _lambda.IFunction = telegram_bot.telegram_bot_lambda