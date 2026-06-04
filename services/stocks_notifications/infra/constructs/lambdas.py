from dataclasses import dataclass

from aws_cdk import Duration, aws_lambda as _lambda, aws_s3 as s3, aws_secretsmanager as secretsmanager
from aws_cdk.aws_lambda_python_alpha import PythonFunction
from constructs import Construct

from services.stocks_notifications.config import STOCK_LAMBDA_DIR, STOCK_SERVICE_CONFIG


STOCK_SERVICE_DIR = STOCK_LAMBDA_DIR.parent
REQUIRED_LISTS_PREFIX = STOCK_SERVICE_CONFIG.required_lists_prefix


@dataclass(frozen=True)
class LambdaResources:
    retrieve_exchange_rates: PythonFunction
    retrieve_market_indices: PythonFunction
    retrieve_stocks: PythonFunction
    generate_message: PythonFunction


def build_lambdas(scope: Construct, bot_data_bucket_name: str) -> LambdaResources:
    retrieve_exchange_rates = PythonFunction(
        scope,
        "RetrieveTwExchangeRatesLambda",
        runtime=STOCK_SERVICE_CONFIG.python_runtime,
        entry=str(STOCK_LAMBDA_DIR / "retrieve_tw_exchange_rates"),
        index="lambda_function.py",
        handler="lambda_handler",
        timeout=Duration.minutes(2),
        environment={"DATA_BUCKET_NAME": bot_data_bucket_name},
    )

    retrieve_market_indices = PythonFunction(
        scope,
        "RetrieveTwMarketIndicesLambda",
        runtime=STOCK_SERVICE_CONFIG.python_runtime,
        entry=str(STOCK_LAMBDA_DIR / "retrieve_tw_market_indices"),
        index="lambda_function.py",
        handler="lambda_handler",
        timeout=Duration.minutes(2),
        environment={"DATA_BUCKET_NAME": bot_data_bucket_name},
    )

    retrieve_stocks = PythonFunction(
        scope,
        "RetrieveTwStocksLambda",
        runtime=STOCK_SERVICE_CONFIG.python_runtime,
        entry=str(STOCK_LAMBDA_DIR / "retrieve_tw_stocks"),
        index="lambda_function.py",
        handler="lambda_handler",
        timeout=Duration.minutes(2),
        environment={"DATA_BUCKET_NAME": bot_data_bucket_name},
    )

    generate_message = PythonFunction(
        scope,
        "InvokeLlmToGenerateMsgLambda",
        runtime=STOCK_SERVICE_CONFIG.python_runtime,
        entry=str(STOCK_LAMBDA_DIR / "invoke_llm_to_generate_msg"),
        index="lambda_function.py",
        handler="lambda_handler",
        timeout=Duration.minutes(3),
        environment={
            "AWS_REGION_OVERRIDE": STOCK_SERVICE_CONFIG.aws_region_override,
            "GEMINI_SECRET_NAME": STOCK_SERVICE_CONFIG.gemini_secret_name,
            "MODEL_ID": STOCK_SERVICE_CONFIG.model_id,
        },
    )

    return LambdaResources(
        retrieve_exchange_rates=retrieve_exchange_rates,
        retrieve_market_indices=retrieve_market_indices,
        retrieve_stocks=retrieve_stocks,
        generate_message=generate_message,
    )


def grant_permissions(
    data_bucket: s3.IBucket,
    gemini_secret: secretsmanager.ISecret,
    lambda_resources: LambdaResources,
) -> None:
    for retrieval_lambda in (
        lambda_resources.retrieve_exchange_rates,
        lambda_resources.retrieve_market_indices,
        lambda_resources.retrieve_stocks,
    ):
        data_bucket.grant_read(retrieval_lambda, STOCK_SERVICE_CONFIG.required_lists_prefix)

    gemini_secret.grant_read(lambda_resources.generate_message)