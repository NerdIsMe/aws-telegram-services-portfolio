
# habit_tracker

You message your Telegram bot and Atlas — a no-nonsense but deeply human coach — replies. It knows your habits, your schedule, and what you skipped yesterday. It nudges you mid-morning if you haven't checked in. It keeps score without you having to maintain a spreadsheet. You just talk to it.

Atlas isn't a rule-based bot. It's a Gemini-powered deep agent that reads and edits its own memory on every turn. The memory is a single Markdown file in S3 — human-readable, table-structured — and the agent treats it like a live database: updating windows, archiving expired results, and adjusting to whatever you throw at it in natural language.

## Demo! (2x speed)

<div align="center">
  <video src="https://github.com/user-attachments/assets/bf6a4f4a-f303-4309-b49d-d6f1c92af81e" width="375" controls>
  </video>
</div>


## High-level design

Two independent workflows share the same agent Lambda:

- **Telegram webhook workflow** — triggered by anything you send to the bot. A message comes in, gets verified, and starts a Step Functions execution that waits for the agent to respond (callback pattern), then delivers the reply.
- **Scheduled reminder workflow** — fires once daily via EventBridge Scheduler. The agent reads MEMORY.md, decides whether a reminder is warranted, and if so sends one. If you haven't responded by mid-morning, it quietly reschedules itself for another nudge later in the day.

```mermaid
flowchart TD
    TG([Telegram message]) --> APIGW[API Gateway HTTP API]
    APIGW --> WebhookSFn[Webhook state machine]
    WebhookSFn --> Verify[telegram-request-verify]
    Verify --> Agent[habit-tracker-agent\nWaitForTaskToken]
    Agent -- callback --> WebhookSFn
    WebhookSFn --> Send[Telegram bot Lambda]
    Send --> TG

    Sched[EventBridge Scheduler\ndaily] --> ReminderSFn[Reminder state machine]
    ReminderSFn --> Prepare[scheduled-reminder-prepare]
    Prepare --> Agent
    Agent -- skip --> Reschedule[scheduled-reminder-reschedule]
    Agent -- deliver --> Send2[Telegram bot Lambda]
    Send2 --> Reschedule

    Agent <--> S3[(S3: MEMORY.md\ncheckpointer.sqlite\nsystem_prompts/)]
```

### Infrastructure layout

```text
habit_tracker/
├── config.py                               # HabitTrackerConfig, HABIT_TRACKER_CONFIG
├── system_prompts/
│   ├── INSTRUCTIONS.md                     # Agent operational rules
│   ├── SOUL.md                             # Atlas persona and tone
│   └── system_messages/
│       └── reminder.md                     # System message injected for scheduled reminders
├── infra/
│   ├── habit_tracker_stack.py              # HabitTrackerStack
│   └── constructs/
│       ├── habit_tracker_core.py           # Lambdas, permissions, shared wiring
│       ├── telegram_webhook_workflow.py    # HTTP API + webhook state machine
│       └── scheduled_reminder_workflow.py  # Reminder state machine + EventBridge schedule
└── lambdas/
    ├── habit-tracker-agent/                # Deep agent — the brain
    ├── scheduled-reminder-prepare/         # Builds the reminder payload from S3
    ├── scheduled-reminder-reschedule/      # Creates the next one-time follow-up schedule
    ├── telegram-request-verify/            # Validates Telegram webhook signatures
    └── set-telegram-webhook/               # CDK trigger — registers the webhook URL on deploy
```

## Detailed logic

### MEMORY.md — the agent's living state

`MEMORY.md` is the single source of truth for Atlas's knowledge about you. It lives in S3, and the agent reads and edits it on every invocation. It is structured as Markdown with fixed sections, each backed by a table when the data is tabular.

```markdown
## User Info
| Field        | Value           |
|--------------|-----------------|
| Name         | ...             |
| Timezone     | Asia/Taipei     |
| Week Start   | Monday          |

## User Habits
| Name        | Frequency | Target | Active |
|-------------|-----------|--------|--------|
| Bouldering  | Weekly    | 2      | yes    |
| Fish oil    | Daily     | 1      | yes    |

## User Preferences
| Preference          | Value   |
|---------------------|---------|
| Reminder time       | morning |

## User's Live Status
| Habit      | Window Start         | Window End           | Count | Target | Status | Scheduled Reminder |
|------------|----------------------|----------------------|-------|--------|--------|--------------------|
| Bouldering | 2026-06-02T00:00:00  | 2026-06-08T23:59:59  | 1     | 2      | OPEN   | COMPLETED          |
| Fish oil   | 2026-06-03T00:00:00  | 2026-06-03T23:59:59  | 0     | 1      | OPEN   | COMPLETED          |

## User's Scheduled Reminders
| Name             | Reminder Time        | Completion Required | Notes        |
|------------------|----------------------|---------------------|--------------|
| Passport renewal | 2026-06-10T10:00:00  | true                | Expires soon |
```

Why tables? The agent can perform exact-match edits — changing a single cell without rewriting the file — which keeps S3 writes small and makes diff-based review straightforward.

**Durable files (S3):** `MEMORY.md`, `history_achievement.md`, `conversation_history/`, `skills/`  
**Ephemeral state (in-memory):** Scratch files created during a single agent run, discarded afterward.

When a tracking window closes, the agent archives it to `history_achievement.md` and removes the row from `## User's Live Status`:

```
2026-06-02T00:00:00 to 2026-06-08T23:59:59: Bouldering (1/2), Running (2/2)
2026-06-03T00:00:00 to 2026-06-03T23:59:59: Fish oil (0/1)
```

### habit-tracker-agent

The agent is a **deep agent** built with the `deepagents` library on top of LangGraph. It receives a message, invokes Gemini (`thinking_level="high"`) with the system prompt and MEMORY.md preloaded, edits the relevant files through tool calls, and returns the final Telegram-formatted reply.

**Cold start — sync from S3:**

```
S3: checkpointer.sqlite → /tmp/habit-tracker/checkpointer.sqlite
S3: system_prompts/     → /tmp/habit-tracker/system_prompts/
```

System prompts are downloaded once per cold start. Because they're large and stable, Gemini's prompt caching kicks in on subsequent warm invocations, cutting input cost materially.

**Invocation — write lock:**

Before the agent runs, the Lambda acquires an S3-based write lock (`write.lock.json`) with a 2-minute TTL. This prevents two concurrent invocations (e.g., a double-tap on the Telegram keyboard) from corrupting MEMORY.md with interleaved edits. A second invocation during the lock period returns a "busy" message immediately.

**Step Functions callback pattern:**

The agent Lambda is invoked with a `task_token`. As soon as the agent produces its final reply, it calls `SendTaskSuccess` back to Step Functions — before the Lambda returns. This unblocks the state machine to proceed to the delivery step while the Lambda finishes its own cleanup (checkpointer sync, token logging).

**After the run:**

```
/tmp/habit-tracker/checkpointer.sqlite → S3: checkpointer.sqlite
```

The SQLite checkpoint holds the LangGraph conversation graph. Persisting it to S3 means the next warm or cold invocation resumes with full conversation context.

**Request timestamp:**

Every message is stamped with the current time before being passed to the agent:

```
{user message}
Time now: 2026-06-03 07:42:15 CEST
```

The agent uses this as the authoritative clock for all time-window reasoning — it never calls `datetime.now()` itself.

### Scheduled reminder workflow

**Daily trigger:** EventBridge Scheduler fires every morning with a configurable flexible window (e.g., ±15 minutes) to spread load.

**Prepare step (`scheduled-reminder-prepare`):** Reads the user's Telegram IDs from the personal-account S3 config, and loads the reminder system message from S3. Assembles the payload that will be passed to the agent.

**Agent decision:** The agent receives a `[SYSTEM MESSAGE]` prefix and checks MEMORY.md to decide: does the user need a reminder right now? It may reply with the actual reminder text (→ `deliver`) or with the special sentinel `[skip reminder]` (→ `skipped`).

**Reschedule step (`scheduled-reminder-reschedule`):**  Runs regardless of whether the agent delivered or skipped. Creates a new one-time EventBridge schedule for a follow-up nudge later in the day:

- The delay is derived from a SHA-256 hash of the execution ARN — deterministic but pseudo-random across runs, spread between `REMINDER_MIN_DELAY_MINUTES` and `REMINDER_MAX_DELAY_MINUTES`.
- The schedule uses `ActionAfterCompletion: DELETE` so it self-cleans after firing.
- If the computed next-fire time falls at or after `REMINDER_END_HOUR`, no schedule is created and the loop stops for the day.

This creates a self-rescheduling nudge loop: reminder → wait → nudge again → wait → nudge again → stop at cutoff.

### Telegram webhook workflow

User message → Telegram → HTTP API Gateway → starts a Step Functions execution synchronously.

**Verify step (`telegram-request-verify`):** Validates the `X-Telegram-Bot-Api-Secret-Token` header and parses the update. Extracts `message.text`, `telegram_user_id`, and `telegram_chat_id`.

**Agent step:** Same `habit-tracker-agent` Lambda, now in `direct_reply` mode. Waits for the callback task token before proceeding.

**Delivery step:** Calls the shared Telegram bot Lambda with `action: send_message_to_chat` and the agent's reply text.

**Webhook registration:** At deploy time, a CDK `Trigger` fires `set-telegram-webhook`, which calls the Telegram Bot API to register the HTTP API URL as the bot's active webhook. Runs automatically after the HTTP stage is deployed.

### Atlas — the persona

Atlas is configured via two system-prompt files loaded from S3:

- **`SOUL.md`** — defines the coach persona: direct, human, high-standards, no robotic phrasing, compassionately challenging.
- **`INSTRUCTIONS.md`** — defines the operational rules: how to read and update MEMORY.md sections, time-window logic, reminder lifecycle, response formatting (only `<b>`, `<i>`, `<u>`, `<s>` HTML tags; no Markdown syntax; no tables in responses).

Atlas always reads the current time from the message stamp, applies all overdue window closures before responding, and keeps its replies concise and scan-friendly.

## Configuration

All tunable values live in [`config.py`](config.py) and [`config.ini`](config.ini):

| Field | Notes |
|---|---|
| `google_model_id` | Gemini model used for the agent |
| `default_timezone` | Brussels — used for request timestamps and reminder scheduling |
| `reminder_start_hour/minute` | Daily EventBridge Scheduler fire time |
| `reminder_end_hour` | Reminders stop self-rescheduling after this hour |
| `reminder_min/max_delay_minutes` | Bounds for the pseudo-random follow-up delay |
| `telegram_bot_name` | Key in the Telegram bots secret for this bot's token |

## Tests

```bash
pytest services/habit_tracker/tests -q
```

Tests cover the agent lambda, write-lock behaviour, MEMORY.md editing via the backend, the reminder reschedule delay logic, and the webhook verification flow.
