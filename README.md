# AWS Telegram Services

Every morning your Telegram lights up with a curated news digest and stock market summary — no scrolling, no noise, just the signal you care about. Throughout the day it nudges you on habits you're tracking, keeping you accountable without the overhead of a dedicated app. This repo is the AWS infrastructure behind that: three scheduled notification services and a habit-tracking bot, all deployed with CDK, each owning its own Lambda code, Step Functions workflows, and configuration.

## What's inside

| Service | What it delivers | CDK stack |
|---|---|---|
| [news_notifications](services/news_notifications/) | Twice-daily news digest for Taiwan and World feeds, in Traditional Chinese and English | `NewsNotificationsStack` |
| [stocks_notifications](services/stocks_notifications/) | Daily Taiwan market summary and US market close, broadcast to Telegram | `StocksNotificationsStack` |
| [habit_tracker](services/habit_tracker/) | Habit check-in and tracking via Telegram bot | `HabitTrackerStack` |

## Architecture

All services share a common platform stack (`SharedInfraStack`) that owns the data bucket, the Gemini API secret, the Telegram bot Lambda alias, and the Telegram bots secret. Each service stack receives these as injected CDK props.

```mermaid
flowchart TD
    App[app.py] --> Shared[SharedInfraStack]
    App --> NewsStack[NewsNotificationsStack]
    App --> StockStack[StocksNotificationsStack]
    App --> HabitStack[HabitTrackerStack]

    Shared --> Bucket[(S3 data bucket)]
    Shared --> GeminiSecret[Gemini secret]
    Shared --> TelegramLambda[Telegram bot Lambda alias]

    NewsStack --> NewsScheduler[EventBridge Scheduler]
    NewsScheduler --> NewsSfn[Step Functions — morning & afternoon × 2 feeds]
    NewsSfn --> RetrieveNews[retrieve_news Lambda]
    NewsSfn --> GenerateNews[generate_message Lambda]
    NewsSfn --> TelegramLambda

    StockStack --> StockScheduler[EventBridge Scheduler]
    StockScheduler --> TwSfn[TW market state machine]
    StockScheduler --> UsSfn[US market state machine]
    TwSfn --> TwRetrieve[Retrieval Lambdas — parallel]
    TwSfn --> TwGenerate[invoke_llm Lambda]
    TwSfn --> TelegramLambda
    UsSfn --> UsRetrieve[retrieve_market_indices Lambda]
    UsSfn --> UsGenerate[invoke_llm Lambda]
    UsSfn --> TelegramLambda

    HabitStack --> HttpApi[API Gateway HTTP API]
    HttpApi --> WebhookSfn[Step Functions — webhook]
    WebhookSfn --> VerifyLambda[telegram-request-verify Lambda]
    WebhookSfn --> AgentLambda[habit-tracker-agent Lambda — callback]
    WebhookSfn --> TelegramLambda

    HabitStack --> ReminderScheduler[EventBridge Scheduler]
    ReminderScheduler --> ReminderSfn[Step Functions — scheduled reminder]
    ReminderSfn --> PrepareLambda[scheduled-reminder-prepare Lambda]
    ReminderSfn --> AgentLambda
    ReminderSfn --> RescheduleLambda[scheduled-reminder-reschedule Lambda]
    ReminderSfn --> TelegramLambda
```

## Repository layout

```text
news-bots/
├── app.py                        # CDK app entry point — registers all service stacks
├── cdk.json
├── pyproject.toml
├── requirements.txt
├── infra/
│   ├── config.py                 # Deployment-wide: account, region, bucket, secret names
│   └── stacks/
│       └── shared_infra_stack.py # SharedInfraStack — bucket, secrets, Telegram Lambda
└── services/
    ├── news_notifications/       # News digest service
    ├── stocks_notifications/     # Stock market service
    └── habit_tracker/            # Habit tracking service
```

Each service folder is self-contained:

```text
services/<service>/
├── __init__.py          # init_stack() — registers the stack with the CDK app
├── config.py            # Service-local runtime constants and workflow configs
├── infra/
│   ├── <service>_stack.py
│   └── constructs/
│       ├── lambdas.py   # Lambda definitions, packaging, permissions
│       └── workflows.py # Step Functions state machines and schedules
├── lambdas/
│   └── <function>/
│       ├── lambda_function.py
│       ├── models.py
│       └── requirements.txt
├── assets/              # S3-managed config files (RSS sources, required lists)
└── tests/
    ├── infra/
    └── lambdas/
```

## External dependencies

All services share these external resources. This repo does not own their lifecycle — `cdk destroy` does not delete them.

| Resource | How it is resolved |
|---|---|
| S3 data bucket | `TELEGRAM_BOT_DATA_BUCKET_NAME` env var, falls back to `BOT_DATA_BUCKET_NAME`, then `my-telegram-bots-{account}-{region}-an` |
| Gemini API secret | Secrets Manager secret at `my-telegram/gemini` (key: `api_key`) |
| Telegram bot Lambda alias | SSM parameter `/my-telegram/lambdas/invoke-telegram-bot/live-arn` |
| Telegram bots secret | Secrets Manager secret at `my-telegram/bots` |

## Deployment

### Prerequisites

- Python 3.13
- Node.js and the AWS CDK CLI (`npm install -g aws-cdk`)
- Docker (for `PythonFunction` bundling)
- AWS credentials for the target account

### Setup

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### Synthesize

```bash
cdk synth
```

### Diff

```bash
cdk diff NewsNotificationsStack
cdk diff StocksNotificationsStack
cdk diff HabitTrackerStack
```

### Deploy

Deploy all stacks:

```bash
cdk deploy SharedInfraStack NewsNotificationsStack StocksNotificationsStack HabitTrackerStack
```

Deploy one service:

```bash
cdk deploy NewsNotificationsStack
```

Override the shared bucket name:

```bash
export TELEGRAM_BOT_DATA_BUCKET_NAME=my-telegram-bots-123456789012-us-east-1-an
cdk deploy NewsNotificationsStack StocksNotificationsStack
```

### Destroy

```bash
cdk destroy NewsNotificationsStack StocksNotificationsStack HabitTrackerStack
```

The shared bucket, Gemini secret, and Telegram bot Lambda are external. Destroy will not touch them.

## Development workflow

1. Edit service-local code under `services/<service>/`.
2. Run the service tests: `pytest services/<service>/tests -q`
3. Run `cdk synth` and `cdk diff` from the repo root.
4. Deploy only the affected stack.

### Run all tests

```bash
pytest -q
```

### Run service tests individually

```bash
pytest services/news_notifications/tests -q
pytest services/stocks_notifications/tests -q
pytest services/habit_tracker/tests -q
```

### Upload S3 assets

Before the news service works end-to-end, each bot prefix in the data bucket needs its RSS source config:

```
s3://<bucket>/taiwan-news-zh-tw-tz-bru/rss_feed_sources.json
s3://<bucket>/world-news-en-tz-bru/rss_feed_sources.json
```

The stocks service reads its required-retrieval lists from:

```
s3://<bucket>/stock-market-notification-zh-tw-tz-bru/required-retrieval-lists/tw_exchange_rates.json
s3://<bucket>/stock-market-notification-zh-tw-tz-bru/required-retrieval-lists/tw_market_indices.json
s3://<bucket>/stock-market-notification-zh-tw-tz-bru/required-retrieval-lists/tw_stocks.json
s3://<bucket>/stock-market-notification-zh-tw-tz-bru/required-retrieval-lists/us_market_indices.json
```

Local copies live under each service's `assets/` directory.
