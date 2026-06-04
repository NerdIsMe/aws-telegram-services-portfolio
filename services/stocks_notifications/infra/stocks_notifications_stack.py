from aws_cdk import Stack
from aws_cdk import aws_lambda as _lambda, aws_s3 as s3, aws_secretsmanager as secretsmanager
from constructs import Construct

from services.stocks_notifications.infra.constructs.lambdas import build_lambdas, grant_permissions
from services.stocks_notifications.infra.constructs.workflows import (
    build_schedules,
    build_tw_state_machine,
    build_us_market_indices_state_machine,
)


class StocksNotificationsStack(Stack):
    """Deploy the stock notification workflows."""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        data_bucket: s3.IBucket,
        gemini_secret: secretsmanager.ISecret,
        telegram_bot_lambda: _lambda.IFunction,
        **kwargs,
    ) -> None:
        """Create the stock notification resources for one service stack."""

        super().__init__(scope, construct_id, **kwargs)

        lambda_resources = build_lambdas(self, data_bucket.bucket_name)
        grant_permissions(data_bucket, gemini_secret, lambda_resources)
        tw_state_machine = build_tw_state_machine(self, lambda_resources, telegram_bot_lambda)
        us_state_machine = build_us_market_indices_state_machine(
            self,
            lambda_resources,
            telegram_bot_lambda,
        )
        build_schedules(
            self,
            tw_state_machine,
            us_state_machine,
            telegram_bot_lambda,
        )