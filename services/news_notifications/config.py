from dataclasses import dataclass
from pathlib import Path

from aws_cdk import aws_lambda as _lambda


NEWS_SERVICE_DIR = Path(__file__).resolve().parent
NEWS_LAMBDA_DIR = NEWS_SERVICE_DIR / "lambdas"
NEWS_ASSETS_DIR = NEWS_SERVICE_DIR / "assets"


@dataclass(frozen=True, slots=True)
class NewsServiceConfig:
    """Service-local configuration for the news notification stack."""

    python_runtime: _lambda.Runtime
    aws_region_override: str
    gemini_secret_name: str
    model_id: str
    timezone_name: str
    morning_lookback_hours: int
    afternoon_lookback_hours: int
    morning_schedule_hour: int
    morning_schedule_minute: int
    afternoon_schedule_hour: int
    afternoon_schedule_minute: int


@dataclass(frozen=True, slots=True)
class NewsWorkflowConfig:
    """Workflow-specific settings for one news feed."""

    construct_suffix: str
    topic: str
    output_language: str
    bot_name: str
    source_id_prefix: str
    headline_count: str


NEWS_SERVICE_CONFIG = NewsServiceConfig(
    python_runtime=_lambda.Runtime.PYTHON_3_13,
    aws_region_override="us-east-1",
    gemini_secret_name="my-telegram/gemini",
    model_id="gemini-3-flash-preview",
    timezone_name="Europe/Brussels",
    morning_lookback_hours=16,
    afternoon_lookback_hours=8,
    morning_schedule_hour=7,
    morning_schedule_minute=30,
    afternoon_schedule_hour=15,
    afternoon_schedule_minute=30,
)

TAIWAN_WORKFLOW = NewsWorkflowConfig(
    construct_suffix="Taiwan",
    topic="Taiwan News",
    output_language="Traditional Chinese",
    bot_name="taiwan-news-zh-tw-tz-bru",
    source_id_prefix="T",
    headline_count="5 to 7",
)

WORLD_WORKFLOW = NewsWorkflowConfig(
    construct_suffix="World",
    topic="World News",
    output_language="English",
    bot_name="world-news-en-tz-bru",
    source_id_prefix="W",
    headline_count="6 to 8",
)