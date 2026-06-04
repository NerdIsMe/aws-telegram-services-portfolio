from __future__ import annotations

from datetime import datetime

from tests.support import REPO_ROOT, load_lambda_module


EXCHANGE_MODULE = load_lambda_module(
    "stock_exchange_rates_lambda",
    REPO_ROOT / "services" / "stock" / "lambdas" / "retrieve_tw_exchange_rates",
    transient_modules=("models",),
)
INDICES_MODULE = load_lambda_module(
    "stock_market_indices_lambda",
    REPO_ROOT / "services" / "stock" / "lambdas" / "retrieve_tw_market_indices",
    transient_modules=("models",),
)
STOCKS_MODULE = load_lambda_module(
    "stock_prices_lambda",
    REPO_ROOT / "services" / "stock" / "lambdas" / "retrieve_tw_stocks",
    transient_modules=("models",),
)


def test_exchange_rate_lambda_handler_builds_expected_response(monkeypatch):
    class FakeDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 5, 25, 16, 0, tzinfo=tz)

    monkeypatch.setattr(EXCHANGE_MODULE, "datetime", FakeDateTime)
    monkeypatch.setattr(
        EXCHANGE_MODULE,
        "load_required_list_from_s3",
        lambda key: {"exchange_rates": [{"name": "USD/TWD", "ticker": "USDTWD=X"}]},
    )
    monkeypatch.setattr(
        EXCHANGE_MODULE,
        "resolve_exchange_rates",
        lambda exchange_rates: {
            "USD/TWD": EXCHANGE_MODULE.ExchangeRateSnapshot(
                latest_value=31.5,
                previous_value=31.0,
                date="2026-05-25",
                search_date="2026-05-25",
            )
        },
    )

    result = EXCHANGE_MODULE.lambda_handler({"required_list_key": "required.json"}, None)

    assert result["searchDate"] == "2026-05-25"
    assert result["exchangeRates"][0]["name"] == "USD/TWD"
    assert result["exchangeRates"][0]["value"] == 31.5
    assert result["exchangeRates"][0]["changes"] == 0.5


def test_market_indices_lambda_handler_builds_expected_response(monkeypatch):
    monkeypatch.setattr(
        INDICES_MODULE,
        "load_required_list_from_s3",
        lambda key: {"indexes": [{"name": "TAIEX", "ticker": "^TWII"}]},
    )
    monkeypatch.setattr(
        INDICES_MODULE,
        "build_index_summary",
        lambda name, ticker: INDICES_MODULE.IndexSummaryWithDate(
            date="2026-05-25",
            name=name,
            closing_index="21345.67",
            change_sign="+",
            change_points="100.25",
            change_percent="0.47",
        ),
    )

    result = INDICES_MODULE.lambda_handler({"required_list_key": "required.json"}, None)

    assert result["date"] == "2026-05-25"
    assert result["indices"][0]["name"] == "TAIEX"
    assert result["indices"][0]["changeSign"] == "+"


def test_stocks_lambda_handler_builds_expected_response(monkeypatch):
    monkeypatch.setattr(
        STOCKS_MODULE,
        "load_required_list_from_s3",
        lambda key: {"stocks": [{"code": "2330", "name": "TSMC"}]},
    )
    monkeypatch.setattr(
        STOCKS_MODULE,
        "build_stock_summary",
        lambda code, name: STOCKS_MODULE.StockSummaryWithDate(
            date="2026-05-25",
            code=code,
            name=name,
            closing_price="980.00",
            change_price="+10.00",
            change_percent="+1.03",
        ),
    )

    result = STOCKS_MODULE.lambda_handler({"required_list_key": "required.json"}, None)

    assert result["Date"] == "2026-05-25"
    assert result["stocks"][0]["Code"] == "2330"
    assert result["stocks"][0]["Name"] == "TSMC"
    assert result["stocks"][0]["changePrice"] == "+10.00"