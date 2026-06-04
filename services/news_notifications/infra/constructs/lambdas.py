from dataclasses import dataclass

from aws_cdk import Duration, aws_lambda as _lambda, aws_s3 as s3, aws_secretsmanager as secretsmanager
from aws_cdk.aws_lambda_python_alpha import PythonFunction
from constructs import Construct

from services.news_notifications.config import NEWS_LAMBDA_DIR, NEWS_SERVICE_CONFIG


NEWS_SERVICE_DIR = NEWS_LAMBDA_DIR.parent


@dataclass(frozen=True)
class LambdaResources:
    retrieve_news: PythonFunction
    generate_message: PythonFunction


def build_lambdas(scope: Construct, bot_data_bucket_name: str) -> LambdaResources:
    retrieve_news = PythonFunction(
        scope,
        "RetrieveNewsLambda",
        runtime=NEWS_SERVICE_CONFIG.python_runtime,
        entry=str(NEWS_LAMBDA_DIR / "retrieve_news"),
        index="lambda_function.py",
        handler="lambda_handler",
        timeout=Duration.minutes(3),
        environment={
            "AWS_REGION_OVERRIDE": NEWS_SERVICE_CONFIG.aws_region_override,
            "BOT_DATA_BUCKET": bot_data_bucket_name,
        },
    )

    generate_message = PythonFunction(
        scope,
        "GenerateNewsMessageLambda",
        runtime=NEWS_SERVICE_CONFIG.python_runtime,
        entry=str(NEWS_LAMBDA_DIR / "generate_message"),
        index="lambda_function.py",
        handler="lambda_handler",
        timeout=Duration.minutes(3),
        environment={
            "AWS_REGION_OVERRIDE": NEWS_SERVICE_CONFIG.aws_region_override,
            "BOT_DATA_BUCKET": bot_data_bucket_name,
            "GEMINI_SECRET_NAME": NEWS_SERVICE_CONFIG.gemini_secret_name,
            "MODEL_ID": NEWS_SERVICE_CONFIG.model_id,
            "TIMEZONE_NAME": NEWS_SERVICE_CONFIG.timezone_name,
        },
    )

    return LambdaResources(
        retrieve_news=retrieve_news,
        generate_message=generate_message,
    )


def grant_permissions(
    data_bucket: s3.IBucket,
    gemini_secret: secretsmanager.ISecret,
    lambda_resources: LambdaResources,
) -> None:
    data_bucket.grant_read(
        lambda_resources.retrieve_news,
        "*/rss_feed_sources.json",
    )
    data_bucket.grant_read_write(
        lambda_resources.generate_message,
        "*/latest_broadcast.txt",
    )
    gemini_secret.grant_read(lambda_resources.generate_message)