from __future__ import annotations
import json
import os
from decimal import Decimal, ROUND_HALF_UP
from functools import lru_cache
from zoneinfo import ZoneInfo

import boto3
import yfinance as yf
from models import IndicesResponse, IndexSummary, IndexSummaryWithDate, RequiredIndexes, RetrievalRequest


TAIPEI_ZONE = ZoneInfo("Asia/Taipei")
BUCKET_NAME = os.getenv("DATA_BUCKET_NAME", "stock-notification-data-local")


def format_history_timestamp(timestamp) -> str:
    if getattr(timestamp, "tzinfo", None) is None:
        return timestamp.strftime("%Y-%m-%d")

    return timestamp.astimezone(TAIPEI_ZONE).strftime("%Y-%m-%d")


def lambda_handler(event, context):
    request = RetrievalRequest.model_validate(event)
    required_indices = RequiredIndexes(**load_required_list_from_s3(request.required_list_key))
    index_summaries = [
        build_index_summary(index.name, index.ticker) for index in required_indices.indexes
    ]

    results = IndicesResponse(
        date=index_summaries[0].date,
        indices=[
            IndexSummary.model_validate(summary.model_dump())
            for summary in index_summaries
        ],
    )

    return results.model_dump(by_alias=True)


@lru_cache(maxsize=16)
def load_required_list_from_s3(required_list_key: str) -> dict:
    s3_client = boto3.client("s3")
    response = s3_client.get_object(Bucket=BUCKET_NAME, Key=required_list_key)
    payload = response["Body"].read().decode("utf-8")
    return json.loads(payload)


def build_index_summary(index_name: str, ticker: str) -> IndexSummaryWithDate:

    history = yf.Ticker(ticker).history(period="2d", interval="1d", auto_adjust=False)
    if len(history.index) < 2:
        raise ValueError(f"Not enough history returned for ticker: {ticker}")

    last_two_rows = history.tail(2)
    previous_close = float(last_two_rows["Close"].iloc[0])
    closing_index = float(last_two_rows["Close"].iloc[1])
    change_points = closing_index - previous_close
    change_percent = (change_points / previous_close) * 100
    trading_date = format_history_timestamp(last_two_rows.index[-1])

    return IndexSummaryWithDate(
        date=trading_date,
        name=index_name,
        closing_index=format_number(closing_index),
        change_sign=format_change_sign(change_points),
        change_points=format_change_points(change_points),
        change_percent=format_percentage(change_percent),
    )


def format_number(value: float) -> str:
    return f"{value:,.2f}"


def format_change_sign(value: float) -> str:
    if value > 0:
        return "+"
    if value < 0:
        return "-"
    return ""


def format_change_points(value: float) -> str:
    return format_number(abs(value))


def format_percentage(value: float) -> str:
    quantized = Decimal(str(abs(value))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"{quantized:.2f}"
