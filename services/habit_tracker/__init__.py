"""Habit tracker service package."""

import aws_cdk as cdk
from aws_cdk import aws_lambda as _lambda, aws_s3 as s3, aws_secretsmanager as secretsmanager

from services.habit_tracker.infra.habit_tracker_stack import HabitTrackerStack


def init_stack(
    app: cdk.App,
    *,
    environment: cdk.Environment,
    data_bucket: s3.IBucket,
    gemini_secret: secretsmanager.ISecret,
    telegram_bot_lambda: _lambda.IFunction,
    telegram_bots_secret: secretsmanager.ISecret,
) -> None:
    """Register the habit tracker service stack with the CDK app.

    Args:
        app: The CDK application.
        environment: The deployment account and region.
        data_bucket: Shared Telegram bot data bucket.
        gemini_secret: Shared Gemini API secret.
        telegram_bot_lambda: Shared Telegram invoke Lambda.
        telegram_bots_secret: Shared Telegram bots secret (for webhook setup trigger).
    """

    HabitTrackerStack(
        app,
        "HabitTrackerStack",
        data_bucket=data_bucket,
        gemini_secret=gemini_secret,
        telegram_bot_lambda=telegram_bot_lambda,
        telegram_bots_secret=telegram_bots_secret,
        env=environment,
    )