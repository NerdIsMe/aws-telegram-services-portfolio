from __future__ import annotations

from datetime import datetime

from botocore.exceptions import ClientError

from tests.support import REPO_ROOT, load_lambda_module


MODULE = load_lambda_module(
    "news_generate_lambda",
    REPO_ROOT / "services" / "news" / "lambdas" / "generate_message",
    transient_modules=("models", "prompts"),
)


def test_load_previous_broadcast_returns_empty_string_for_missing_object(monkeypatch):
    class FakeS3Client:
        def get_object(self, Bucket, Key):
            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")

    monkeypatch.setattr(MODULE.boto3, "client", lambda *args, **kwargs: FakeS3Client())

    assert MODULE.load_previous_broadcast("taiwan-news-zh-tw-tz-bru") == ""


def test_lambda_handler_generates_message_with_source_links_and_saves_broadcast(monkeypatch):
    saved = {}

    class FakeDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 5, 25, 9, 30, tzinfo=tz)

    class FakeClient:
        def __init__(self, api_key):
            self.api_key = api_key
            self.models = self

        def generate_content(self, **kwargs):
            class Response:
                text = "Morning briefing [T001]"

            return Response()

    monkeypatch.setattr(MODULE, "datetime", FakeDateTime)
    monkeypatch.setattr(MODULE, "get_google_api_key", lambda: "api-key")
    monkeypatch.setattr(MODULE, "load_previous_broadcast", lambda bot_name: "<a href='x'>old</a>")
    monkeypatch.setattr(MODULE, "save_latest_broadcast", lambda bot_name, message: saved.update({"bot_name": bot_name, "message": message}))
    monkeypatch.setattr(MODULE.genai, "Client", FakeClient)
    monkeypatch.setattr(MODULE.types, "GenerateContentConfig", lambda **kwargs: kwargs)
    monkeypatch.setattr(MODULE.types, "ThinkingConfig", lambda **kwargs: kwargs)

    result = MODULE.lambda_handler(
        {
            "bot_name": "taiwan-news-zh-tw-tz-bru",
            "topic": "Taiwan News",
            "output_language": "Traditional Chinese",
            "headline_count": "5 to 7",
            "articles": [
                {
                    "source_id": "T001",
                    "title": "Headline",
                    "summary": "Summary",
                    "link": "https://example.com/headline",
                    "published": "2026-05-25 09:00:00",
                    "source": "Example Feed",
                }
            ],
        },
        None,
    )

    assert result["modelId"] == MODULE.MODEL_ID
    assert result["generatedMessage"] == 'Morning briefing <a href="https://example.com/headline">[T001]</a>'
    assert saved == {
        "bot_name": "taiwan-news-zh-tw-tz-bru",
        "message": 'Morning briefing <a href="https://example.com/headline">[T001]</a>',
    }