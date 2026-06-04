from __future__ import annotations

from aws_cdk import Stack
from aws_cdk import aws_lambda as _lambda, aws_s3 as s3, aws_secretsmanager as secretsmanager
from constructs import Construct

from services.habit_tracker.config import (
    HABIT_TRACKER_SERVICE_CONFIG,
    HabitTrackerServiceConfig,
)
from services.habit_tracker.infra.constructs import (
    HabitTrackerCore,
    ScheduledReminderWorkflow,
    TelegramWebhookWorkflow,
)


class HabitTrackerStack(Stack):
    """Deploy the habit tracker service resources."""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        data_bucket: s3.IBucket,
        gemini_secret: secretsmanager.ISecret,
        telegram_bot_lambda: _lambda.IFunction,
        telegram_bots_secret: secretsmanager.ISecret,
        service_config: HabitTrackerServiceConfig = HABIT_TRACKER_SERVICE_CONFIG,
        **kwargs: object,
    ) -> None:
        """Create the habit tracker resources for one service stack.

        Args:
            scope: The construct scope.
            construct_id: The construct identifier.
            data_bucket: Shared Telegram bot data bucket.
            gemini_secret: Shared Gemini API secret.
            telegram_bot_lambda: Shared Telegram invoke Lambda.
            telegram_bots_secret: Shared Telegram bots secret (for webhook setup trigger).
            service_config: Service-local deployment settings.
            **kwargs: Additional CDK stack keyword arguments.
        """

        super().__init__(scope, construct_id, **kwargs)

        core = HabitTrackerCore(
            self,
            "HabitTrackerCore",
            data_bucket=data_bucket,
            personal_account_bucket=data_bucket,
            gemini_secret=gemini_secret,
            service_config=service_config,
        )

        TelegramWebhookWorkflow(
            self,
            "TelegramWebhookWorkflow",
            agent_function=core.agent_function,
            verifier_function=core.verifier_function,
            telegram_sender_function=telegram_bot_lambda,
            telegram_webhook_secret=service_config.telegram_webhook_secret,
            telegram_bots_secret=telegram_bots_secret,
            lambda_root=service_config.lambda_root,
            telegram_bot_name=service_config.telegram_bot_name,
        )
        ScheduledReminderWorkflow(
            self,
            "ScheduledReminderWorkflow",
            agent_function=core.agent_function,
            reminder_function=core.reminder_function,
            reminder_reschedule_function=core.reminder_reschedule_function,
            telegram_sender_function=telegram_bot_lambda,
            default_timezone=service_config.default_timezone,
            starter_hour=service_config.scheduled_reminder.starter_hour,
            starter_minute=service_config.scheduled_reminder.starter_minute,
            starter_flexible_window_minutes=(
                service_config.scheduled_reminder.starter_flexible_window_minutes
            ),
        )