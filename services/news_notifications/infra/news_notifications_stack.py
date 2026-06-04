from aws_cdk import Stack
from aws_cdk import aws_lambda as _lambda, aws_s3 as s3, aws_secretsmanager as secretsmanager
from constructs import Construct

from services.news_notifications.config import TAIWAN_WORKFLOW, WORLD_WORKFLOW
from services.news_notifications.infra.constructs.lambdas import build_lambdas, grant_permissions
from services.news_notifications.infra.constructs.workflows import build_scheduled_news_workflow


class NewsNotificationsStack(Stack):
    """Deploy the news notification workflows."""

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
        """Create the news notification resources for one service stack."""

        super().__init__(scope, construct_id, **kwargs)

        lambda_resources = build_lambdas(self, data_bucket.bucket_name)
        grant_permissions(data_bucket, gemini_secret, lambda_resources)

        build_scheduled_news_workflow(
            self,
            TAIWAN_WORKFLOW,
            lambda_resources,
            telegram_bot_lambda,
        )
        build_scheduled_news_workflow(
            self,
            WORLD_WORKFLOW,
            lambda_resources,
            telegram_bot_lambda,
        )