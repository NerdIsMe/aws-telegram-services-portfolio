# news_notifications

Twice a day, a curated news digest lands in your Telegram — in the language you want, focused on the topics you care about, free of anything you already read this morning. No links to click, no feeds to scroll. The bot reads the web for you, asks an AI to cut the noise, and delivers the headlines inline with clickable source citations.

This service deploys the AWS infrastructure that makes that happen: two scheduled Step Functions workflows, one for Taiwan news in Traditional Chinese and one for World news in English, each running a morning edition and an afternoon edition.

## High-level design

An **EventBridge Scheduler** fires twice a day per feed. Each trigger starts a **Step Functions state machine** that runs three steps in sequence:

1. **retrieve_news** — pulls RSS feeds, filters to the lookback window, and returns a ranked article list.
2. **generate_message** — hands the articles to Gemini with a system prompt, gets back a Telegram-ready digest with inline source citations.
3. **Telegram bot Lambda** — broadcasts the digest to all subscribers of that bot.

```mermaid
flowchart LR
    Sched[EventBridge Scheduler\nmorning / afternoon] --> SFn[Step Functions]
    SFn --> R[retrieve_news]
    R --> G[generate_message]
    G --> T[Telegram bot Lambda]
    T --> Users([Telegram subscribers])

    S3[(S3 bucket)] -. rss_feed_sources.json .-> R
    S3 -. latest_broadcast.txt .-> G
    G -. save digest .-> S3
    SM[Secrets Manager\nGemini API key] --> G
```

### Feeds and schedules

| Feed | Language | Headlines | Morning | Afternoon |
|---|---|---|---|---|
| Taiwan News | Traditional Chinese | 5–7 | 07:30 Brussels | 15:30 Brussels |
| World News | English | 6–8 | 07:30 Brussels | 15:30 Brussels |

Morning editions look back **16 hours**; afternoon editions look back **8 hours**. Both run on weekdays and weekends.

### Infrastructure layout

```text
news_notifications/
├── config.py                         # NewsServiceConfig, NewsWorkflowConfig, TAIWAN_WORKFLOW, WORLD_WORKFLOW
├── infra/
│   ├── news_notifications_stack.py   # NewsNotificationsStack
│   └── constructs/
│       ├── lambdas.py                # PythonFunction definitions, permissions
│       └── workflows.py              # State machines, EventBridge Scheduler rules
├── lambdas/
│   ├── retrieve_news/
│   │   ├── lambda_function.py
│   │   └── models.py
│   └── generate_message/
│       ├── lambda_function.py
│       ├── models.py
│       └── prompts.py
├── assets/
│   ├── taiwan-news-zh-tw-tz-bru/rss_feed_sources.json
│   └── world-news-en-tz-bru/rss_feed_sources.json
└── tests/
    ├── infra/
    └── lambdas/
```

## Detailed logic

### retrieve_news

**Entry payload** (passed by Step Functions):

```json
{
    "bot_name": "taiwan-news-zh-tw-tz-bru",
    "source_id_prefix": "T",
    "hours_lookback": 16,
    "timezone_name": "Europe/Brussels"
}
```

1. Loads `{bot_name}/rss_feed_sources.json` from S3. The file is a JSON array of RSS URLs (strings or `{"url": "..."}` objects).
2. Iterates every feed with `feedparser`. Extracts `published_parsed` or falls back to parsing the raw date string.
3. Converts each timestamp to the configured timezone and drops articles older than the lookback window.
4. Strips HTML tags from summaries, sorts by recency, and assigns sequential source IDs (`T001`, `T002`, … or `W001`, `W002`, …).

**Response** (written to `$.news_result` in the state machine):

```json
{
    "region": "us-east-1",
    "botName": "taiwan-news-zh-tw-tz-bru",
    "sourceIdPrefix": "T",
    "articles": [
        {
            "source_id": "T001",
            "title": "...",
            "summary": "...",
            "link": "https://...",
            "published": "2026-06-03 07:12:00",
            "source": "CNA"
        }
    ]
}
```

### generate_message

**Entry payload** (assembled by Step Functions from `$.news_result`):

```json
{
    "bot_name": "taiwan-news-zh-tw-tz-bru",
    "topic": "Taiwan News",
    "output_language": "Traditional Chinese",
    "headline_count": "5 to 7",
    "articles": [...]
}
```

1. Loads `{bot_name}/latest_broadcast.txt` from S3 — the previous digest — so the AI can avoid repeating yesterday's stories.
2. Strips anchor tags from the previous broadcast before feeding it to the model (the model should not see its own hyperlinks).
3. Calls **Gemini** (`gemini-3-flash-preview`) with a system prompt that instructs it to:
   - Write a neutral, factual Telegram digest in the requested language.
   - Deduplicate against the previous broadcast — only report genuinely new facts.
   - Cite every factual claim with its `source_id` in square brackets inline (e.g., `Apple launched a new chip [T001].`).
   - Use only `<b>` and `<i>` HTML tags for formatting.
   - Never emit URLs — only bracketed IDs.
4. Post-processes the model output: replaces `[T001]` tokens with `<a href="https://...">` anchor tags using the source map built from the article list.
5. Saves the final message to `{bot_name}/latest_broadcast.txt` for the next run's dedup.

**Response** (written to `$.llm_result`):

```json
{
    "modelId": "gemini-3-flash-preview",
    "generatedMessage": "<b>Taiwan News — 2026-06-03 07:30 CEST</b>\n\n..."
}
```

### Telegram broadcast

The shared Telegram bot Lambda receives:

```json
{
    "bot_name": "taiwan-news-zh-tw-tz-bru",
    "action": "broadcast",
    "message_text": "<b>Taiwan News — ...</b>\n\n..."
}
```

It pushes the message to every subscriber of that bot with `parse_mode=HTML`.

### S3 asset: rss_feed_sources.json

Place one file per bot under the bot's prefix in the shared data bucket:

```
s3://<bucket>/taiwan-news-zh-tw-tz-bru/rss_feed_sources.json
s3://<bucket>/world-news-en-tz-bru/rss_feed_sources.json
```

Accepted formats:

```json
["https://feed1.example.com/rss", "https://feed2.example.com/rss"]
```

```json
[{"url": "https://feed1.example.com/rss"}, {"url": "https://feed2.example.com/rss"}]
```

Local copies live in [`assets/`](assets/).

## Configuration

All tunable values live in [`config.py`](config.py):

| Field | Value | Notes |
|---|---|---|
| `model_id` | `gemini-3-flash-preview` | Gemini model for both workflows |
| `timezone_name` | `Europe/Brussels` | Schedule and timestamp display timezone |
| `morning_lookback_hours` | `16` | Articles published in the last N hours |
| `afternoon_lookback_hours` | `8` | |
| `morning_schedule_hour/minute` | `7:30` | EventBridge Scheduler fire time |
| `afternoon_schedule_hour/minute` | `15:30` | |

## Tests

```bash
pytest services/news_notifications/tests -q
```

Infrastructure tests use the CDK `assertions` module to verify Lambda wiring, IAM grants, and state machine topology without deploying.
