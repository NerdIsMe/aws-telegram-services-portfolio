# stocks_notifications

Before the Taiwan market opens, a Telegram message summarises yesterday's closing prices, index movements, and exchange rates. After the US market closes, another one arrives with the major indices. You never miss a relevant number, and you never had to check anything yourself.

This service deploys the infrastructure: two independently scheduled Step Functions workflows — one for Taiwan, one for the US — each retrieving live market data, generating a plain-language digest with an LLM, and broadcasting it to a Telegram bot.

## High-level design

Two **EventBridge Scheduler** rules fire on weekday schedules. Each triggers a **Step Functions state machine**:

- **TW workflow** — retrieves exchange rates, market indices, and individual stock prices in parallel, then generates a bilingual digest.
- **US workflow** — retrieves US market index data, then generates a closing summary.

Both workflows hand their market data to the same `invoke_llm_to_generate_msg` Lambda, which calls Gemma on Google AI and returns a Telegram-ready message.

```mermaid
flowchart LR
    TwSched[EventBridge Scheduler\nMon–Fri 08:00 Brussels] --> TwSfn[TW state machine]
    UsSched[EventBridge Scheduler\nMon–Fri 16:10 New York] --> UsSfn[US state machine]

    TwSfn --> Par{Parallel branches}
    Par --> ExRate[retrieve_tw_exchange_rates]
    Par --> TwIdx[retrieve_tw_market_indices]
    Par --> Stocks[retrieve_tw_stocks]
    ExRate & TwIdx & Stocks --> LLM_TW[invoke_llm]
    LLM_TW --> TG[Telegram bot Lambda]

    UsSfn --> UsIdx[retrieve_market_indices]
    UsIdx --> LLM_US[invoke_llm]
    LLM_US --> TG

    S3[(S3 required lists)] -. JSON config .-> ExRate & TwIdx & Stocks & UsIdx
    YF[Yahoo Finance] -. yfinance .-> Stocks
    SM[Secrets Manager\nGemini API key] --> LLM_TW & LLM_US
    TG --> Users([Telegram subscribers])
```

### Schedules

| Workflow | Schedule | Timezone |
|---|---|---|
| TW market | Weekdays 08:00 | Europe/Brussels |
| US market | Weekdays 16:10 | America/New_York |

### Infrastructure layout

```text
stocks_notifications/
├── config.py                            # StockServiceConfig, STOCK_SERVICE_CONFIG
├── infra/
│   ├── stocks_notifications_stack.py    # StocksNotificationsStack
│   └── constructs/
│       ├── lambdas.py                   # PythonFunction definitions, permissions
│       └── workflows.py                 # State machines, EventBridge Scheduler rules
├── lambdas/
│   ├── retrieve_tw_exchange_rates/
│   ├── retrieve_tw_market_indices/
│   ├── retrieve_tw_stocks/
│   └── invoke_llm_to_generate_msg/
├── assets/
│   └── stock-market-notification-zh-tw-tz-bru/
│       └── required-retrieval-lists/
└── tests/
    ├── infra/
    └── lambdas/
```

## Detailed logic

### Required-retrieval lists

Instead of hardcoding which stocks or indices to fetch, every retrieval Lambda reads a JSON config from S3 that specifies what to retrieve. This lets you add or remove tickers by updating a file in S3 without redeploying.

The S3 keys are defined in `config.py` and injected into each Lambda's Step Functions payload:

```
s3://<bucket>/stock-market-notification-zh-tw-tz-bru/required-retrieval-lists/tw_exchange_rates.json
s3://<bucket>/stock-market-notification-zh-tw-tz-bru/required-retrieval-lists/tw_market_indices.json
s3://<bucket>/stock-market-notification-zh-tw-tz-bru/required-retrieval-lists/tw_stocks.json
s3://<bucket>/stock-market-notification-zh-tw-tz-bru/required-retrieval-lists/us_market_indices.json
```

Local copies live in [`assets/`](assets/).

### TW state machine — parallel retrieval

The TW workflow runs three retrieval branches in parallel using a Step Functions `Parallel` state, then merges the results before calling the LLM:

```
Parallel {
  branch 1: retrieve_tw_exchange_rates  → $.exchange_rates
  branch 2: retrieve_tw_market_indices  → $.market_indices
  branch 3: retrieve_tw_stocks          → $.stock_prices
}
→ invoke_llm_to_generate_msg (timezone: Asia/Taipei)
→ Telegram bot
```

**Why parallel?** The three retrieval Lambdas hit independent sources. Running them concurrently cuts the total retrieval time from ~3× to ~1× the slowest single call.

### retrieve_tw_stocks

**Entry payload** (from Step Functions):

```json
{"required_list_key": "stock-market-notification-zh-tw-tz-bru/required-retrieval-lists/tw_stocks.json"}
```

1. Loads the required-list JSON from S3 (result is `lru_cache`-cached for warm Lambda reuse).
2. For each stock code, calls `yfinance` with `period="5d"` to get the last two trading days.
   - Tries `.TW` suffix first (TWSE), then `.TWO` (OTC), and raises if both are empty.
3. Computes closing price, change in price (+/−), and percentage change.
4. Returns all stocks with Taipei-localised trading dates.

**Response excerpt:**

```json
{
    "date": "2026-06-03",
    "stocks": [
        {
            "code": "2330",
            "name": "台積電",
            "closingPrice": "1050.00",
            "changePrice": "+15.00",
            "changePercent": "+1.45"
        }
    ]
}
```

### retrieve_tw_exchange_rates and retrieve_tw_market_indices

Follow the same pattern: load the required list from S3, fetch the specified instruments, return structured data for the LLM stage.

### invoke_llm_to_generate_msg

**Entry payload** (TW workflow):

```json
{
    "timezone": "Asia/Taipei",
    "exchange_rates": {...},
    "market_indices": {...},
    "stock_prices": {...}
}
```

**Entry payload** (US workflow):

```json
{
    "timezone": "America/New_York",
    "market_indices": {...}
}
```

1. Resolves today's date in the workflow's timezone.
2. Calls **Gemma** (`models/gemma-4-31b-it` via Google AI) with `thinking_level="high"` and the market data serialised as the user message.
3. The system prompt instructs the model to write a Telegram-formatted market summary in Traditional Chinese with the date, key figures, and brief commentary.

**Response:**

```json
{
    "modelId": "models/gemma-4-31b-it",
    "referenceDate": "2026-06-03",
    "generatedMessage": "..."
}
```

### Telegram broadcast

Both workflows invoke the shared Telegram bot Lambda with:

```json
{
    "bot_name": "stock-market-notification-zh-tw-tz-bru",
    "action": "broadcast",
    "message_text": "..."
}
```

## Configuration

All tunable values live in [`config.py`](config.py):

| Field | Value | Notes |
|---|---|---|
| `model_id` | `models/gemma-4-31b-it` | Google Gemma model |
| `taipei_timezone` | `Asia/Taipei` | Used for TW data dates |
| `new_york_timezone` | `America/New_York` | Used for US data dates |
| `tw_schedule_hour/minute` | `8:00` | EventBridge fire time, Brussels |
| `us_schedule_hour/minute` | `16:10` | EventBridge fire time, New York |

## Tests

```bash
pytest services/stocks_notifications/tests -q
```

Infrastructure tests verify Lambda wiring, parallel branch topology, IAM grants, and schedule definitions without deploying.
