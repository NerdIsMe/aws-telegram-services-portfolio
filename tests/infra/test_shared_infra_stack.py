from aws_cdk import App, assertions

from infra.config import DeploymentConfig
from infra.stacks.shared_infra_stack import SharedInfraStack


def test_shared_infra_stack_owns_shared_buckets_and_imports_external_dependencies() -> None:
    deployment_config = DeploymentConfig(
        account="123456789012",
        region="us-east-1",
        telegram_bot_data_bucket_name="telegram-owned-bucket",
        gemini_secret_name="my-telegram/gemini",
        telegram_bots_secret_name="my-telegram/bots",
    )
    app = App()
    stack = SharedInfraStack(
        app,
        "SharedInfraStackTest",
        deployment_config=deployment_config,
        env=deployment_config.environment,
    )

    template = assertions.Template.from_stack(stack)

    template.resource_count_is("AWS::S3::Bucket", 0)
    template.resource_count_is("AWS::SecretsManager::Secret", 0)
    template.resource_count_is("AWS::SSM::Parameter", 0)
    template.resource_count_is("AWS::Lambda::Function", 1)
    template.resource_count_is("AWS::Lambda::Alias", 1)
    template.has_resource_properties(
        "AWS::Lambda::Function",
        {
            "Environment": {
                "Variables": {
                    "AWS_REGION_OVERRIDE": "us-east-1",
                    "BOT_DATA_BUCKET": assertions.Match.any_value(),
                    "TELEGRAM_BOTS_SECRET_NAME": "my-telegram/bots",
                }
            }
        },
    )


def test_shared_infra_stack_exposes_service_interfaces() -> None:
    deployment_config = DeploymentConfig(
        account="123456789012",
        region="us-east-1",
        telegram_bot_data_bucket_name="telegram-owned-bucket",
        gemini_secret_name="my-telegram/gemini",
        telegram_bots_secret_name="my-telegram/bots",
    )
    app = App()
    stack = SharedInfraStack(
        app,
        "SharedInfraStackSurfaceTest",
        deployment_config=deployment_config,
        env=deployment_config.environment,
    )

    assert stack.telegram_bot_data_bucket is not None
    assert stack.gemini_secret.secret_name == deployment_config.gemini_secret_name
    assert stack.telegram_bots_secret.secret_name == deployment_config.telegram_bots_secret_name
    assert stack.telegram_bot_lambda is not None