from __future__ import annotations

from aws_cdk import Duration
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as _lambda
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_s3_deployment as s3_deployment
from aws_cdk import aws_secretsmanager as secretsmanager
from aws_cdk.aws_lambda_python_alpha import PythonFunction
from constructs import Construct

from services.habit_tracker.config import HabitTrackerServiceConfig


class HabitTrackerCore(Construct):
    """Own Lambda packaging and runtime configuration for habit tracking."""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        data_bucket: s3.IBucket,
        personal_account_bucket: s3.IBucket,
        gemini_secret: secretsmanager.ISecret,
        service_config: HabitTrackerServiceConfig,
    ) -> None:
        """Create the service Lambdas, prompt deployment, and IAM grants.

        Args:
            scope: The construct scope.
            construct_id: The construct identifier.
            data_bucket: Shared bucket for habit tracker state and prompts.
            personal_account_bucket: Bucket holding the personal account document.
            gemini_secret: Secret containing the Gemini API key.
            service_config: Service-local deployment settings.
        """

        super().__init__(scope, construct_id)

        normalized_s3_prefix = service_config.data_prefix.strip("/")
        s3_prefix_root = "" if not normalized_s3_prefix else f"{normalized_s3_prefix}/"
        google_model = service_config.google_model
        reminder_config = service_config.scheduled_reminder

        s3_deployment.BucketDeployment(
            self,
            "SystemPromptsDeployment",
            destination_bucket=data_bucket,
            destination_key_prefix=f"{s3_prefix_root}system_prompts",
            sources=[s3_deployment.Source.asset(str(service_config.system_prompts_dir))],
        )

        self.agent_function = PythonFunction(
            self,
            "AgentFunction",
            runtime=service_config.python_runtime,
            entry=str(service_config.lambda_root / "habit-tracker-agent"),
            index="lambda_function.py",
            handler="lambda_handler",
            timeout=Duration.minutes(2),
            memory_size=1536,
            environment={
                "S3_BUCKET_NAME": data_bucket.bucket_name,
                "S3_PREFIX": service_config.data_prefix,
                "SECRETS_MANAGER_SECRET_NAME": gemini_secret.secret_name,
                "SECRETS_MANAGER_SECRET_KEY": service_config.secret_key,
                "GOOGLE_MODEL_ID": google_model.model_id,
                "GOOGLE_MODEL_INPUT_COST_PER_MILLION": str(
                    google_model.input_cost_per_million
                ),
                "GOOGLE_MODEL_CACHED_INPUT_COST_PER_MILLION": str(
                    google_model.cached_input_cost_per_million
                ),
                "GOOGLE_MODEL_OUTPUT_COST_PER_MILLION": str(
                    google_model.output_cost_per_million
                ),
                "DEFAULT_TIMEZONE": service_config.default_timezone,
                "WRITE_LOCK_EXPIRY_SECONDS": "120",
                "LOG_LEVEL": "INFO",
            },
        )

        self.verifier_function = PythonFunction(
            self,
            "TelegramRequestVerifierFunction",
            runtime=service_config.python_runtime,
            entry=str(service_config.lambda_root / "telegram-request-verify"),
            index="lambda_function.py",
            handler="lambda_handler",
            timeout=Duration.seconds(30),
            memory_size=128,
            environment={
                "PERSONAL_ACCOUNT_S3_BUCKET": personal_account_bucket.bucket_name,
                "PERSONAL_ACCOUNT_S3_KEY": service_config.personal_account_s3_key,
                "TELEGRAM_BOT_NAME": service_config.telegram_bot_name,
                "LOG_LEVEL": "INFO",
            },
        )

        self.reminder_function = PythonFunction(
            self,
            "ReminderPreparationFunction",
            runtime=service_config.python_runtime,
            entry=str(service_config.lambda_root / "scheduled-reminder-prepare"),
            index="lambda_function.py",
            handler="lambda_handler",
            timeout=Duration.seconds(30),
            memory_size=128,
            environment={
                "PERSONAL_ACCOUNT_S3_BUCKET": personal_account_bucket.bucket_name,
                "PERSONAL_ACCOUNT_S3_KEY": service_config.personal_account_s3_key,
                "S3_BUCKET_NAME": data_bucket.bucket_name,
                "S3_PREFIX": service_config.data_prefix,
                "TELEGRAM_BOT_NAME": service_config.telegram_bot_name,
                "LOG_LEVEL": "INFO",
            },
        )

        self.reminder_reschedule_function = PythonFunction(
            self,
            "ReminderRescheduleFunction",
            runtime=service_config.python_runtime,
            entry=str(service_config.lambda_root / "scheduled-reminder-reschedule"),
            index="lambda_function.py",
            handler="lambda_handler",
            timeout=Duration.seconds(30),
            memory_size=128,
            environment={
                "DEFAULT_TIMEZONE": service_config.default_timezone,
                "REMINDER_MIN_DELAY_MINUTES": str(reminder_config.min_delay_minutes),
                "REMINDER_MAX_DELAY_MINUTES": str(reminder_config.max_delay_minutes),
                "REMINDER_END_HOUR": str(reminder_config.end_hour),
                "REMINDER_SCHEDULE_PREFIX": "habit-tracker-reminder-next",
                "LOG_LEVEL": "INFO",
            },
        )

        data_bucket.grant_read_write(self.agent_function)
        gemini_secret.grant_read(self.agent_function)
        personal_account_bucket.grant_read(self.verifier_function)
        personal_account_bucket.grant_read(self.reminder_function)
        self.agent_function.add_to_role_policy(
            iam.PolicyStatement(
                actions=["states:SendTaskSuccess", "states:SendTaskFailure"],
                resources=["*"],
            )
        )
        self.reminder_reschedule_function.add_to_role_policy(
            iam.PolicyStatement(
                actions=["scheduler:CreateSchedule"],
                resources=["*"],
            )
        )
        self.reminder_reschedule_function.add_to_role_policy(
            iam.PolicyStatement(
                actions=["iam:PassRole"],
                resources=["*"],
                conditions={
                    "StringEquals": {
                        "iam:PassedToService": "scheduler.amazonaws.com",
                    }
                },
            )
        )