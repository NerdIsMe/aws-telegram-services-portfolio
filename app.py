#!/usr/bin/env python3

from __future__ import annotations

import aws_cdk as cdk

from infra.config import load_deployment_config
from infra.stacks.shared_infra_stack import SharedInfraStack
import services.habit_tracker as habit_tracker_service
import services.news_notifications as news_service
import services.stocks_notifications as stock_service


def build_app() -> cdk.App:
    """Build the CDK application and register shared and service stacks."""

    app = cdk.App()
    deployment_config = load_deployment_config()
    shared_infra_stack = SharedInfraStack(
        app,
        "SharedInfraStack",
        deployment_config=deployment_config,
        env=deployment_config.environment,
    )

    common_kwargs = dict(
        environment=deployment_config.environment,
        data_bucket=shared_infra_stack.telegram_bot_data_bucket,
        gemini_secret=shared_infra_stack.gemini_secret,
        telegram_bot_lambda=shared_infra_stack.telegram_bot_lambda,
    )

    habit_tracker_service.init_stack(
        app,
        **common_kwargs,
        telegram_bots_secret=shared_infra_stack.telegram_bots_secret,
    )
    news_service.init_stack(app, **common_kwargs)
    stock_service.init_stack(app, **common_kwargs)

    return app


def main() -> None:
    """Synthesize the CDK application."""

    app = build_app()
    app.synth()


if __name__ == "__main__":
    main()