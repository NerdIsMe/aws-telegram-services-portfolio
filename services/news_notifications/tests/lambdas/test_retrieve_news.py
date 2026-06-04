from __future__ import annotations

import io
import json
from datetime import datetime, timedelta, timezone

from tests.support import REPO_ROOT, load_lambda_module


MODULE = load_lambda_module(
    "news_retrieve_lambda",
    REPO_ROOT / "services" / "news" / "lambdas" / "retrieve_news",
    transient_modules=("models",),
)


def test_load_feed_urls_accepts_json_array_and_dict_entries(monkeypatch):
    class FakeS3Client:
        def get_object(self, Bucket, Key):
            payload = json.dumps([
                "https://example.com/rss-a",
                {"url": " https://example.com/rss-b "},
            ])
            return {"Body": io.BytesIO(payload.encode("utf-8"))}

    monkeypatch.setattr(MODULE.boto3, "client", lambda *args, **kwargs: FakeS3Client())

    urls = MODULE.load_feed_urls("taiwan-news-zh-tw-tz-bru")

    assert urls == ["https://example.com/rss-a", "https://example.com/rss-b"]


def test_lambda_handler_returns_recent_articles_sorted_with_source_ids(monkeypatch):
    recent_time = datetime.now(timezone.utc)
    old_time = recent_time - timedelta(days=2)

    class FakeFeed:
        def __init__(self):
            self.bozo = False
            self.feed = {"title": "Example Feed"}
            self.entries = [
                {
                    "title": "Recent article",
                    "link": "https://example.com/recent",
                    "summary": "<p>Recent summary</p>",
                    "published_parsed": recent_time.utctimetuple(),
                },
                {
                    "title": "Old article",
                    "link": "https://example.com/old",
                    "summary": "<p>Old summary</p>",
                    "published_parsed": old_time.utctimetuple(),
                },
            ]

    monkeypatch.setattr(MODULE, "load_feed_urls", lambda bot_name: ["https://example.com/feed"])
    monkeypatch.setattr(MODULE.feedparser, "parse", lambda url: FakeFeed())

    result = MODULE.lambda_handler(
        {
            "bot_name": "taiwan-news-zh-tw-tz-bru",
            "source_id_prefix": "T",
            "hours_lookback": 12,
            "timezone_name": "Asia/Taipei",
        },
        None,
    )

    assert result["botName"] == "taiwan-news-zh-tw-tz-bru"
    assert result["sourceIdPrefix"] == "T"
    assert len(result["articles"]) == 1
    assert result["articles"][0]["source_id"] == "T001"
    assert result["articles"][0]["source"] == "Example Feed"
    assert result["articles"][0]["summary"] == "Recent summary"