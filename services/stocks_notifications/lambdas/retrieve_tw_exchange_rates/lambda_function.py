from __future__ import annotations
import json
import os
from datetime import datetime
from functools import lru_cache
from typing import Dict, List, NamedTuple
from zoneinfo import ZoneInfo

import boto3
import yfinance as yf

from models import ExchangeRate, ExchangeRateSummaryItem, ExchangeRateSummaryResponse, RequiredExchangeRates, RetrievalRequest

ROUND_DECIMALS = 4
YFINANCE_PERIOD = "5d"
YFINANCE_INTERVAL = "1d"
TAIPEI_TIMEZONE = "Asia/Taipei"
TAIPEI_ZONE = ZoneInfo(TAIPEI_TIMEZONE)

BUCKET_NAME = os.getenv("DATA_BUCKET_NAME", "stock-notification-data-local")

class ExchangeRateSnapshot(NamedTuple):
    latest_value: float
    previous_value: float | None
    date: str
    search_date: str


def format_history_timestamp(timestamp) -> str:
    if getattr(timestamp, "tzinfo", None) is None:
        return timestamp.strftime("%Y-%m-%d")

    return timestamp.astimezone(TAIPEI_ZONE).strftime("%Y-%m-%d")


def lambda_handler(event, context):
    request = RetrievalRequest.model_validate(event)
    required = RequiredExchangeRates(**load_required_list_from_s3(request.required_list_key))

    resolved_snapshots = resolve_exchange_rates(
        required.exchange_rates,
    )

    summary = build_exchange_rate_summary(resolved_snapshots)

    response = ExchangeRateSummaryResponse(
        search_date=datetime.now(ZoneInfo(TAIPEI_TIMEZONE)).strftime("%Y-%m-%d"),

        exchange_rates=summary,
    )

    return response.model_dump(by_alias=True)


@lru_cache(maxsize=16)
def load_required_list_from_s3(required_list_key: str) -> dict:
    s3_client = boto3.client("s3")
    response = s3_client.get_object(Bucket=BUCKET_NAME, Key=required_list_key)
    payload = response["Body"].read().decode("utf-8")
    return json.loads(payload)


def resolve_exchange_rates(
    required_exchange_rates: List[ExchangeRate],
) -> tuple[Dict[str, ExchangeRateSnapshot], str]:
    resolved_snapshots: Dict[str, ExchangeRateSnapshot] = {}

    for exchange_rate in required_exchange_rates:
        snapshot = fetch_exchange_rate_snapshot(exchange_rate.ticker)
        resolved_snapshots[exchange_rate.name] = snapshot

    return resolved_snapshots


def fetch_exchange_rate_snapshot(ticker: str) -> ExchangeRateSnapshot:
    history = yf.Ticker(ticker).history(
        period=YFINANCE_PERIOD,
        interval=YFINANCE_INTERVAL,
        auto_adjust=False,
    )

    if history.empty:
        raise ValueError(f"No history returned for exchange rate ticker: {ticker}")

    search_date = format_history_timestamp(history.index[-1])
    available_history = history.dropna(subset=["Close"])
    if available_history.empty:
        raise ValueError(f"No valid close price returned for exchange rate ticker: {ticker}")

    last_two_rows = available_history.tail(2)
    latest_row = last_two_rows.iloc[-1]
    previous_row = last_two_rows.iloc[-2] if len(last_two_rows.index) > 1 else None
    return ExchangeRateSnapshot(
        latest_value=float(latest_row["Close"]),
        previous_value=float(previous_row["Close"]) if previous_row is not None else None,
        date=format_history_timestamp(last_two_rows.index[-1]),
        search_date=search_date,
    )


def build_exchange_rate_summary(
    resolved_snapshots: Dict[str, ExchangeRateSnapshot],
) -> List[ExchangeRateSummaryItem]:

    summary: List[ExchangeRateSummaryItem] = []
    for name, snapshot in resolved_snapshots.items():
        latest_value = snapshot.latest_value
        prev_value = snapshot.previous_value
        changes = (latest_value - prev_value) if prev_value is not None else None
        change_percent = ((changes / prev_value)*100 if prev_value else None) if changes is not None else None

        summary.append(
            ExchangeRateSummaryItem(
                name=name,
                date=snapshot.date,
                value=round(latest_value, ROUND_DECIMALS),
                changes=round(changes, ROUND_DECIMALS) if changes is not None else None,
                change_percent=round(change_percent, ROUND_DECIMALS) if change_percent is not None else None,
            )
        )

    return summary