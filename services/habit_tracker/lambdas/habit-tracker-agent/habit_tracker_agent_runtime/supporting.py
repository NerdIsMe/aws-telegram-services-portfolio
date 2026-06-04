from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from langchain.messages import HumanMessage


LOGGER = logging.getLogger(__name__)


def build_system_prompt(prompts_dir: Path) -> str:
    """Builds the combined system prompt from the cached prompt files."""
    return "\n\n".join(
        [
            (prompts_dir / "INSTRUCTIONS.md").read_text(encoding="utf-8"),
            (prompts_dir / "SOUL.md").read_text(encoding="utf-8"),
        ]
    )


def prune_checkpoint_if_needed(agent: Any, thread_config: dict[str, Any], threshold: int = 100) -> None:
    """
    Checks the history length. If it exceeds the threshold, it replaces 
    all checkpoint steps with only the latest state to keep the DB small.
    In deepagents 0.6.1, it uses DeltaChannel which can anchor the new state to the last user message, so the agent can continue to reason over the full history without losing context, while keeping the checkpoint performant.
    """
    checkpointer = getattr(agent, "checkpointer", None)
    if checkpointer is None:
        return

    list_checkpoints = getattr(checkpointer, "list", None)
    delete_thread = getattr(checkpointer, "delete_thread", None)
    if not callable(list_checkpoints) or not callable(delete_thread):
        return

    # 1. Count how many checkpoints currently exist for this thread.
    # Using limit=threshold+1 is a fast way to check if we exceeded the limit
    # without loading the whole DB.
    history = list(list_checkpoints(thread_config, limit=threshold + 1))
    
    # 2. Only run the expensive wipe/re-inject if we hit the limit
    if len(history) > threshold:
        latest_state = agent.get_state(thread_config)
        
        if latest_state and latest_state.values:
            thread_id = thread_config["configurable"]["thread_id"]
            
            # Determine the node context so the DeltaChannel knows how to anchor the new write
            last_node = latest_state.next[0] if latest_state.next else "__start__"
            
            # Wipe the heavy DB history
            delete_thread(thread_id)
            
            # Write the single, fully-flattened state as a new baseline anchor
            agent.update_state(thread_config, latest_state.values, as_node=last_node)

def extract_response_text(response: dict[str, Any]) -> str:
    """Extracts the final pure-text response from the agent result."""
    last_message = response["messages"][-1]
    content = getattr(last_message, "content", None)
    if content is None and isinstance(last_message, dict):
        content = last_message.get("content", "")
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        blocks: list[str] = []
        for block in content:
            if isinstance(block, dict) and "text" in block:
                blocks.append(str(block["text"]))
            else:
                blocks.append(str(block))
        return "\n".join(blocks).strip()
    return str(content).strip()


def format_message_usage(
    message: Any,
    input_cost_per_million: float | None = None,
    cached_input_cost_per_million: float | None = None,
    output_cost_per_million: float | None = None,
) -> dict[str, float | int] | None:
    """Formats message token usage and cost details when metadata is present."""
    usage_metadata = getattr(message, "usage_metadata", None)
    if usage_metadata is None and isinstance(message, dict):
        usage_metadata = message.get("usage_metadata")

    if not usage_metadata:
        return None

    input_rate = input_cost_per_million or 0.0
    cached_input_rate = cached_input_cost_per_million or 0.0
    output_rate = output_cost_per_million or 0.0

    input_token_details = usage_metadata.get("input_token_details", {})
    output_token_details = usage_metadata.get("output_token_details", {})

    input_tokens = usage_metadata.get("input_tokens", 0)
    cached_input_tokens = input_token_details.get("cache_read", 0)
    non_cached_input_tokens = max(input_tokens - cached_input_tokens, 0)
    output_tokens = usage_metadata.get("output_tokens", 0)
    reasoning_tokens = output_token_details.get("reasoning", 0)
    total_tokens = usage_metadata.get("total_tokens", input_tokens + output_tokens)

    total_cost = (
        (non_cached_input_tokens / 1_000_000) * input_rate
        + (cached_input_tokens / 1_000_000) * cached_input_rate
        + (output_tokens / 1_000_000) * output_rate
    )

    return {
        "total_tokens": total_tokens,
        "input_tokens": input_tokens,
        "cached_input_tokens": cached_input_tokens,
        "non_cached_input_tokens": non_cached_input_tokens,
        "output_tokens": output_tokens,
        "reasoning_tokens": reasoning_tokens,
        "total_cost": total_cost,
    }


def _is_human_message(message: Any) -> bool:
    if isinstance(message, HumanMessage):
        return True

    return False


def _latest_turn_messages(messages: list[Any]) -> list[Any]:
    latest_human_index = None
    for index in range(len(messages) - 1, -1, -1):
        if _is_human_message(messages[index]):
            latest_human_index = index
            break

    if latest_human_index is None:
        return messages

    return messages[latest_human_index:]


def summarize_token_usage(
    messages: list[Any],
    input_cost_per_million: float | None = None,
    cached_input_cost_per_million: float | None = None,
    output_cost_per_million: float | None = None,
) -> dict[str, float | int]:
    """Aggregates token usage and cost across a message list."""
    latest_turn_messages = _latest_turn_messages(messages)
    totals: dict[str, float | int] = {
        "message_count": 0,
        "messages_with_usage": 0,
        "total_tokens": 0,
        "input_tokens": 0,
        "cached_input_tokens": 0,
        "non_cached_input_tokens": 0,
        "output_tokens": 0,
        "reasoning_tokens": 0,
        "total_cost": 0.0,
    }

    for message in latest_turn_messages:
        totals["message_count"] += 1
        usage_summary = format_message_usage(
            message,
            input_cost_per_million=input_cost_per_million,
            cached_input_cost_per_million=cached_input_cost_per_million,
            output_cost_per_million=output_cost_per_million,
        )
        if usage_summary is None:
            continue

        totals["messages_with_usage"] += 1
        totals["total_tokens"] += int(usage_summary["total_tokens"])
        totals["input_tokens"] += int(usage_summary["input_tokens"])
        totals["cached_input_tokens"] += int(usage_summary["cached_input_tokens"])
        totals["non_cached_input_tokens"] += int(usage_summary["non_cached_input_tokens"])
        totals["output_tokens"] += int(usage_summary["output_tokens"])
        totals["reasoning_tokens"] += int(usage_summary["reasoning_tokens"])
        totals["total_cost"] = float(totals["total_cost"]) + float(usage_summary["total_cost"])

    return totals


def log_message_trace(
    messages: list[Any],
    input_cost_per_million: float | None = None,
    cached_input_cost_per_million: float | None = None,
    output_cost_per_million: float | None = None,
) -> None:
    """Logs the notebook-style message trace for debugging in Lambda."""
    latest_turn_messages = _latest_turn_messages(messages)
    log_lines = ["Latest Turn Message Trace:"]
    for index, message in enumerate(latest_turn_messages, start=1):
        log_lines.append(f"[{index}] {message.__class__.__name__}")

        tool_calls = getattr(message, "tool_calls", None) or []
        if tool_calls:
            log_lines.append("  Tool calls:")
            for tool_call in tool_calls:
                log_lines.append(f"    - {tool_call['name']}: {tool_call['args']}")

        if getattr(message, "name", None):
            log_lines.append(f"  Name: {message.name}")

        if getattr(message, "tool_call_id", None):
            log_lines.append(f"  Tool call id: {message.tool_call_id}")

        usage_summary = format_message_usage(
            message,
            input_cost_per_million=input_cost_per_million,
            cached_input_cost_per_million=cached_input_cost_per_million,
            output_cost_per_million=output_cost_per_million,
        )
        if usage_summary is not None:
            log_lines.append(
                "  Usage: "
                f"{usage_summary['total_tokens']} total | "
                f"input {usage_summary['input_tokens']} | "
                f"cached {usage_summary['cached_input_tokens']} | "
                f"non-cached {usage_summary['non_cached_input_tokens']} | "
                f"output {usage_summary['output_tokens']} | "
                f"reasoning {usage_summary['reasoning_tokens']} | "
                f"cost ${float(usage_summary['total_cost']):.6f}"
            )

        content = getattr(message, "content", "")
        if isinstance(content, list):
            log_lines.append("  Content:")
            for block in content:
                if isinstance(block, dict) and "text" in block:
                    log_lines.append(f"    {block['text']}")
                else:
                    log_lines.append(f"    {block}")
        else:
            log_lines.append(f"  Content: {content}")

        log_lines.append("")

    LOGGER.info("\n%s", "\n".join(log_lines).rstrip())


def log_token_usage_summary(
    messages: list[Any],
    input_cost_per_million: float | None = None,
    cached_input_cost_per_million: float | None = None,
    output_cost_per_million: float | None = None,
) -> None:
    """Logs aggregate token usage for the latest invocation."""
    usage_summary = summarize_token_usage(
        messages,
        input_cost_per_million=input_cost_per_million,
        cached_input_cost_per_million=cached_input_cost_per_million,
        output_cost_per_million=output_cost_per_million,
    )
    LOGGER.info(
        "Token usage summary: %s total messages | %s with usage metadata | %s total tokens | input %s | cached %s | non-cached %s | output %s | reasoning %s | cost $%.6f",
        usage_summary["message_count"],
        usage_summary["messages_with_usage"],
        usage_summary["total_tokens"],
        usage_summary["input_tokens"],
        usage_summary["cached_input_tokens"],
        usage_summary["non_cached_input_tokens"],
        usage_summary["output_tokens"],
        usage_summary["reasoning_tokens"],
        float(usage_summary["total_cost"]),
    )