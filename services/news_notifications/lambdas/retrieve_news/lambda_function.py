from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

import boto3
import feedparser

from models import NewsCollection, RetrieveNewsRequest


REGION = os.getenv("AWS_REGION_OVERRIDE", "us-east-1")
BOT_DATA_BUCKET = os.getenv("BOT_DATA_BUCKET", "news-notification-data-local")
RSS_FEED_SOURCES_KEY = "rss_feed_sources.json"

logging.basicConfig(level=logging.WARNING, format="%(asctime)s - %(levelname)s - %(message)s")


def load_feed_urls(bot_name: str) -> list[str]:
    s3_client = boto3.client("s3", region_name=REGION)
    response = s3_client.get_object(
        Bucket=BOT_DATA_BUCKET,
        Key=f"{bot_name}/{RSS_FEED_SOURCES_KEY}",
    )
    payload = json.loads(response["Body"].read().decode("utf-8"))

    if not isinstance(payload, list):
        raise ValueError("rss_feed_sources.json must contain a JSON array")

    feed_urls: list[str] = []
    for index, item in enumerate(payload, start=1):
        if isinstance(item, str):
            url = item.strip()
        elif isinstance(item, dict):
            raw_url = item.get("url", "")
            url = raw_url.strip() if isinstance(raw_url, str) else ""
        else:
            url = ""

        if not url:
            raise ValueError(f"rss_feed_sources.json entry #{index} is missing a non-empty url")
        feed_urls.append(url)

    if not feed_urls:
        raise ValueError("rss_feed_sources.json must contain at least one RSS URL")

    return feed_urls


def parse_entry_datetime(entry: Any, target_zone: ZoneInfo) -> datetime | None:
    struct_time = entry.get("published_parsed") or entry.get("updated_parsed") or entry.get("created_parsed")
    if struct_time:
        dt_utc = datetime(*struct_time[:6], tzinfo=timezone.utc)
        return dt_utc.astimezone(target_zone)

    raw_date = entry.get("published") or entry.get("updated") or entry.get("pubDate") or ""
    if not raw_date:
        logging.warning("Article missing all date fields. Title: %s", entry.get("title", "Unknown"))
        return None

    clean_date = re.sub(r"\s+", " ", raw_date.replace("\xa0", " ")).strip()
    clean_date = re.sub(r",(\d)", r", \1", clean_date)

    try:
        dt_utc = datetime.strptime(clean_date, "%a, %d %b %Y %H:%M:%S %z")
    except ValueError:
        logging.warning(
            "Failed to parse date. title=%s raw=%r cleaned=%r",
            entry.get("title", "Unknown Title"),
            raw_date,
            clean_date,
        )
        return None

    return dt_utc.astimezone(target_zone)


def fetch_recent_news(request: RetrieveNewsRequest) -> NewsCollection:
    target_zone = ZoneInfo(request.timezone_name)
    now_local = datetime.now(target_zone)
    cutoff_time = now_local - timedelta(hours=request.hours_lookback)
    recent_news: list[dict[str, str]] = []
    feed_urls = load_feed_urls(request.bot_name)

    for url in feed_urls:
        try:
            feed = feedparser.parse(url)
            if feed.bozo and hasattr(feed, "bozo_exception"):
                logging.warning("Warning parsing %s: %s", url, feed.bozo_exception)

            source_name = feed.feed.get("title", url)
            for entry in feed.entries:
                dt_local = parse_entry_datetime(entry, target_zone)
                if dt_local is None or dt_local <= cutoff_time:
                    continue

                recent_news.append(
                    {
                        "title": entry.get("title", "No Title"),
                        "link": entry.get("link", ""),
                        "summary": re.sub(r"<[^>]+>", "", entry.get("summary", "")).strip(),
                        "published": dt_local.strftime("%Y-%m-%d %H:%M:%S"),
                        "source": source_name,
                    }
                )
        except Exception as exc:
            logging.error("Error accessing feed %s: %s", url, exc)

    recent_news.sort(key=lambda item: item["published"], reverse=True)

    prepared_news = []
    for index, item in enumerate(recent_news, start=1):
        prepared_news.append(
            {
                "source_id": f"{request.source_id_prefix}{index:03d}",
                **item,
            }
        )

    return NewsCollection.model_validate({"articles": prepared_news})


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    request = RetrieveNewsRequest.model_validate(event)
    collection = fetch_recent_news(request)

    return {
        "region": REGION,
        "botName": request.bot_name,
        "sourceIdPrefix": request.source_id_prefix,
        **collection.model_dump(mode="json"),
    }