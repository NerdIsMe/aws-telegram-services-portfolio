from pathlib import Path

from aws_cdk import BundlingFileAccess, Duration
from aws_cdk import aws_lambda as _lambda, aws_s3 as s3, aws_secretsmanager as secretsmanager
from aws_cdk.aws_lambda_python_alpha import BundlingOptions, PythonFunction
from constructs import Construct


TELEGRAM_BOT_LAMBDA_DIR = Path(__file__).resolve().parents[2] / "lambdas" / "telegram_bot_invoke"
INVOKE_TELEGRAM_BOT_ALIAS_NAME = "live"


class TelegramBotConstruct(Construct):
    """Shared Telegram bot runtime and invocation surface."""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        bot_data_bucket: s3.IBucket,
        telegram_bots_secret: secretsmanager.ISecret,
        region: str,
    ) -> None:
        """Build the Telegram bot Lambda and expose a stable invocation alias."""

        super().__init__(scope, construct_id)

        self.invoke_telegram_bot = PythonFunction(
            self,
            "InvokeTelegramBotLambda",
            runtime=_lambda.Runtime.PYTHON_3_13,
            entry=str(TELEGRAM_BOT_LAMBDA_DIR),
            bundling=BundlingOptions(
                asset_excludes=["__pycache__", "*.pyc", "bot_runtime"],
                bundling_file_access=BundlingFileAccess.VOLUME_COPY,
            ),
            index="lambda_function.py",
            handler="lambda_handler",
            timeout=Duration.minutes(2),
            environment={
                "AWS_REGION_OVERRIDE": region,
                "BOT_DATA_BUCKET": bot_data_bucket.bucket_name,
                "TELEGRAM_BOTS_SECRET_NAME": telegram_bots_secret.secret_name,
            },
        )

        telegram_bots_secret.grant_read(self.invoke_telegram_bot)
        bot_data_bucket.grant_read_write(self.invoke_telegram_bot, "*/bot/*")

        self.invoke_telegram_bot_alias = _lambda.Alias(
            self,
            "InvokeTelegramBotLambdaAlias",
            alias_name=INVOKE_TELEGRAM_BOT_ALIAS_NAME,
            version=self.invoke_telegram_bot.current_version,
        )
        self.telegram_bot_lambda: _lambda.IFunction = self.invoke_telegram_bot_alias