from __future__ import annotations

from datetime import datetime

from tests.support import REPO_ROOT, load_lambda_module


MODULE = load_lambda_module(
    "stock_invoke_llm_lambda",
    REPO_ROOT / "services" / "stock" / "lambdas" / "invoke_llm_to_generate_msg",
    transient_modules=("models", "prompts"),
)


def test_lambda_handler_generates_market_summary(monkeypatch):
    class FakeDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 5, 25, 16, 0, tzinfo=tz)

    class FakeClient:
        def __init__(self, api_key):
            self.api_key = api_key
            self.models = self

        def generate_content(self, **kwargs):
            class Response:
                text = "Market summary"

            return Response()

    monkeypatch.setattr(MODULE, "datetime", FakeDateTime)
    monkeypatch.setattr(MODULE, "get_google_api_key", lambda: "api-key")
    monkeypatch.setattr(MODULE.genai, "Client", FakeClient)
    monkeypatch.setattr(MODULE.types, "GenerateContentConfig", lambda **kwargs: kwargs)
    monkeypatch.setattr(MODULE.types, "ThinkingConfig", lambda **kwargs: kwargs)

    result = MODULE.lambda_handler(
        {
            "timezone": "Asia/Taipei",
            "market_indices": {
                "date": "2026-05-25",
                "indices": [
                    {
                        "name": "TAIEX",
                        "closingIndex": "21345.67",
                        "changeSign": "+",
                        "changePoints": "100.25",
                        "changePercent": "0.47",
                    }
                ],
            },
        },
        None,
    )

    assert result == {
        "modelId": MODULE.MODEL_ID,
        "referenceDate": "2026-05-25",
        "generatedMessage": "Market summary",
    }