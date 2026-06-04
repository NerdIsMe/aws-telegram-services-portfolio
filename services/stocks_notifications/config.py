from dataclasses import dataclass
from pathlib import Path

from aws_cdk import aws_lambda as _lambda


STOCK_SERVICE_DIR = Path(__file__).resolve().parent
STOCK_LAMBDA_DIR = STOCK_SERVICE_DIR / "lambdas"
STOCK_ASSETS_DIR = STOCK_SERVICE_DIR / "assets"


@dataclass(frozen=True, slots=True)
class StockServiceConfig:
    """Service-local configuration for the stock notification stack."""

    python_runtime: _lambda.Runtime
    aws_region_override: str
    gemini_secret_name: str
    model_id: str
    required_lists_prefix: str
    bot_name: str
    taipei_timezone: str
    new_york_timezone: str
    tw_exchange_rates_required_list_key: str
    tw_market_indices_required_list_key: str
    tw_stocks_required_list_key: str
    us_market_indices_required_list_key: str
    tw_schedule_timezone: str
    tw_schedule_hour: int
    tw_schedule_minute: int
    us_schedule_timezone: str
    us_schedule_hour: int
    us_schedule_minute: int


STOCK_SERVICE_CONFIG = StockServiceConfig(
    python_runtime=_lambda.Runtime.PYTHON_3_13,
    aws_region_override="us-east-1",
    gemini_secret_name="my-telegram/gemini",
    model_id="models/gemma-4-31b-it",
    required_lists_prefix="stock-market-notification-zh-tw-tz-bru/required-retrieval-lists/*",
    bot_name="stock-market-notification-zh-tw-tz-bru",
    taipei_timezone="Asia/Taipei",
    new_york_timezone="America/New_York",
    tw_exchange_rates_required_list_key="stock-market-notification-zh-tw-tz-bru/required-retrieval-lists/tw_exchange_rates.json",
    tw_market_indices_required_list_key="stock-market-notification-zh-tw-tz-bru/required-retrieval-lists/tw_market_indices.json",
    tw_stocks_required_list_key="stock-market-notification-zh-tw-tz-bru/required-retrieval-lists/tw_stocks.json",
    us_market_indices_required_list_key="stock-market-notification-zh-tw-tz-bru/required-retrieval-lists/us_market_indices.json",
    tw_schedule_timezone="Europe/Brussels",
    tw_schedule_hour=8,
    tw_schedule_minute=0,
    us_schedule_timezone="America/New_York",
    us_schedule_hour=16,
    us_schedule_minute=10,
)