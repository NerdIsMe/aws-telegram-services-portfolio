from __future__ import annotations

from typing import Any

from deepagents import HarnessProfile
from deepagents import register_harness_profile
from deepagents.backends.protocol import BackendProtocol
from deepagents.middleware.summarization import SummarizationMiddleware
from langchain_core.language_models.chat_models import BaseChatModel


PROFILE_PROVIDER = "google_genai"
DEFAULT_TRIGGER = ("messages", 50)
DEFAULT_KEEP = ("messages", 20)
EXCLUDED_TOOLS = frozenset({"write_todos", "task", "execute"})
EXCLUDED_MIDDLEWARE = frozenset({"SummarizationMiddleware"})
_PROFILE_STATE: dict[str, dict[str, Any]] = {}
_REGISTERED_PROFILE_KEYS: set[str] = set()


def build_google_harness_profile_key(model_id: str) -> str:
    return f"{PROFILE_PROVIDER}:{model_id}"


def _build_summarization_middleware(profile_key: str) -> list[object]:
    profile_state = _PROFILE_STATE[profile_key]
    return [
        SummarizationMiddleware(
            model=profile_state["model"],
            backend=profile_state["backend"],
            trigger=DEFAULT_TRIGGER,
            keep=DEFAULT_KEEP,
        )
    ]


def ensure_habit_tracker_harness_profile(
    *,
    model_id: str,
    summarization_model: BaseChatModel,
    backend: BackendProtocol,
) -> str:
    profile_key = build_google_harness_profile_key(model_id)
    _PROFILE_STATE[profile_key] = {
        "model": summarization_model,
        "backend": backend,
    }
    if profile_key not in _REGISTERED_PROFILE_KEYS:
        register_harness_profile(
            profile_key,
            HarnessProfile(
                excluded_tools=EXCLUDED_TOOLS,
                excluded_middleware=EXCLUDED_MIDDLEWARE,
                extra_middleware=lambda: _build_summarization_middleware(profile_key),
            ),
        )
        _REGISTERED_PROFILE_KEYS.add(profile_key)
    return profile_key