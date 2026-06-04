from __future__ import annotations
import json
import os
from decimal import Decimal, ROUND_HALF_UP
from functools import lru_cache
from zoneinfo import ZoneInfo

import boto3
import yfinance as yf
from models import RequiredStocks, RetrievalRequest, StockSummary, StockSummaryWithDate, StocksResponse


YAHOO_TICKER_SUFFIXES = (".TW", ".TWO")
TAIPEI_ZONE = ZoneInfo("Asia/Taipei")
BUCKET_NAME = os.getenv("DATA_BUCKET_NAME", "stock-notification-data-local")


def format_history_timestamp(timestamp) -> str:
    if getattr(timestamp, "tzinfo", None) is None:
        return timestamp.strftime("%Y-%m-%d")

    return timestamp.astimezone(TAIPEI_ZONE).strftime("%Y-%m-%d")


def lambda_handler(event, context):
    request = RetrievalRequest.model_validate(event)
    required_stocks = RequiredStocks(**load_required_list_from_s3(request.required_list_key))
    stock_summaries = [
        build_stock_summary(stock.code, stock.name) for stock in required_stocks.stocks
    ]

    results = StocksResponse(
        date=stock_summaries[0].date,
        stocks=[
            StockSummary.model_validate(summary.model_dump())
            for summary in stock_summaries
        ],
    )

    return results.model_dump(by_alias=True)


@lru_cache(maxsize=16)
def load_required_list_from_s3(required_list_key: str) -> dict:
    s3_client = boto3.client("s3")
    response = s3_client.get_object(Bucket=BUCKET_NAME, Key=required_list_key)
    payload = response["Body"].read().decode("utf-8")
    return json.loads(payload)


def build_stock_summary(code: str, name: str) -> StockSummaryWithDate:
    history = get_stock_history(code)
    if len(history.index) < 2:
        raise ValueError(f"Not enough history returned for stock code: {code}")

    last_two_rows = history.tail(2)
    previous_close = float(last_two_rows["Close"].iloc[0])
    closing_price = float(last_two_rows["Close"].iloc[1])
    change_price = closing_price - previous_close
    change_percent = (change_price / previous_close) * 100
    trading_date = format_history_timestamp(last_two_rows.index[-1])

    return StockSummaryWithDate(
        date=trading_date,
        code=code,
        name=name,
        closing_price=format_number(closing_price),
        change_price=format_change_value(change_price),
        change_percent=format_percentage(change_percent),
    )


def get_stock_history(code: str):
    for suffix in YAHOO_TICKER_SUFFIXES:
        ticker = f"{code}{suffix}"
        history = yf.Ticker(ticker).history(period="5d", interval="1d", auto_adjust=False)
        if not history.empty:
            return history

    raise ValueError(f"Unable to fetch Yahoo Finance history for stock code: {code}")


def format_number(value: float) -> str:
    return f"{value:.2f}"


def format_change_value(value: float) -> str:
    if value > 0:
        return f"+{format_number(value)}"
    return format_number(value)


def format_percentage(value: float) -> str:
    quantized = Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if quantized > 0:
        return f"+{quantized:.2f}"
    return f"{quantized:.2f}"