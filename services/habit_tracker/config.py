from __future__ import annotations

import configparser
from dataclasses import dataclass
from pathlib import Path

from aws_cdk import aws_lambda as _lambda


HABIT_TRACKER_SERVICE_DIR = Path(__file__).resolve().parent
HABIT_TRACKER_LAMBDA_ROOT = HABIT_TRACKER_SERVICE_DIR / "lambdas"
HABIT_TRACKER_SYSTEM_PROMPTS_DIR = HABIT_TRACKER_SERVICE_DIR / "system_prompts"


@dataclass(frozen=True, slots=True)
class GoogleModelConfig:
    """Google model pricing and identifier settings for habit tracker."""

    model_id: str
    input_cost_per_million: float
    cached_input_cost_per_million: float
    output_cost_per_million: float


@dataclass(frozen=True, slots=True)
class ScheduledReminderConfig:
    """Schedule settings for the daily habit reminder workflow."""

    starter_hour: str
    starter_minute: str
    starter_flexible_window_minutes: int
    min_delay_minutes: int
    max_delay_minutes: int
    end_hour: int


@dataclass(frozen=True, slots=True)
class HabitTrackerServiceConfig:
    """Service-local deployment settings for habit tracker."""

    python_runtime: _lambda.Runtime
    data_prefix: str
    personal_account_s3_key: str
    secret_key: str
    default_timezone: str
    telegram_bot_name: str
    telegram_webhook_secret: str
    google_model: GoogleModelConfig
    scheduled_reminder: ScheduledReminderConfig
    lambda_root: Path
    system_prompts_dir: Path


_config_parser = configparser.ConfigParser()
_config_parser.read(HABIT_TRACKER_SERVICE_DIR / "config.ini")
_TELEGRAM_WEBHOOK_SECRET = _config_parser["webhook"]["telegram_webhook_secret"]

HABIT_TRACKER_SERVICE_CONFIG = HabitTrackerServiceConfig(
    python_runtime=_lambda.Runtime.PYTHON_3_13,
    data_prefix="habit-tracker/",
    personal_account_s3_key="personal_account.json",
    secret_key="habit_tracker_api_key",
    default_timezone="Europe/Brussels",
    telegram_bot_name="habit-tracker",
    telegram_webhook_secret=_TELEGRAM_WEBHOOK_SECRET,
    google_model=GoogleModelConfig(
        model_id="gemini-3.1-flash-lite",
        input_cost_per_million=0.25,
        cached_input_cost_per_million=0.025,
        output_cost_per_million=1.5,
    ),
    scheduled_reminder=ScheduledReminderConfig(
        starter_hour="07",
        starter_minute="45",
        starter_flexible_window_minutes=30,
        min_delay_minutes=40,
        max_delay_minutes=60,
        end_hour=23,
    ),
    lambda_root=HABIT_TRACKER_LAMBDA_ROOT,
    system_prompts_dir=HABIT_TRACKER_SYSTEM_PROMPTS_DIR,
)