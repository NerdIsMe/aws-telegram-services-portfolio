from __future__ import annotations

from pathlib import Path
from typing import Callable
from typing import Any

from deepagents.graph import create_deep_agent
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.checkpoint.sqlite import SqliteSaver

from habit_tracker_agent_runtime.backend import HabitTrackerRuntimeBackend
from habit_tracker_agent_runtime.summarization import ensure_habit_tracker_harness_profile
from habit_tracker_agent_runtime.supporting import build_system_prompt, prune_checkpoint_if_needed
from habit_tracker_agent_runtime.supporting import extract_response_text
from habit_tracker_agent_runtime.supporting import log_message_trace
from habit_tracker_agent_runtime.supporting import log_token_usage_summary
from habit_tracker_agent_runtime.tools import get_time_in_timezone


def invoke_habit_tracker_agent(
    *,
    message: str,
    google_api_key: str,
    google_model_id: str,
    input_cost_per_million: float | None = None,
    cached_input_cost_per_million: float | None = None,
    output_cost_per_million: float | None = None,
    thread_id: str,
    default_timezone: str,
    s3_client: Any,
    bucket_name: str,
    agent_backend_prefix: str,
    checkpoint_path: Path,
    prompts_dir: Path,
    on_response_ready: Callable[[str], None] | None = None,
) -> str:
    """Runs the deep agent against the local runtime tree.

    Args:
        message: The input message text.
        google_api_key: The resolved Google API key.
        google_model_id: The Gemini model identifier.
        input_cost_per_million: The non-cached input token price per million.
        cached_input_cost_per_million: The cached input token price per million.
        output_cost_per_million: The output token price per million.
        thread_id: The checkpoint thread ID for this conversation.
        default_timezone: The timezone used to stamp the request.
        s3_client: The S3 client used for durable agent file access.
        bucket_name: The S3 bucket holding durable agent files.
        agent_backend_prefix: The S3 prefix holding durable agent files.
        checkpoint_path: The local sqlite checkpoint path.
        prompts_dir: The local system prompt directory.
        on_response_ready: Optional hook invoked once the final response text is ready.

    Returns:
        The final pure-text agent response.
    """
    google_model = ChatGoogleGenerativeAI(
        api_key=google_api_key,
        model=google_model_id,
        thinking_level="high",
    )
    summarization_model = ChatGoogleGenerativeAI(
        api_key=google_api_key,
        model=google_model_id,
        thinking_level="low",
    )

    message_payload = {
        "messages": [
            {
                "role": "user",
                "content": f"{message}\n Time now: {get_time_in_timezone(default_timezone)}",
            }
        ]
    }
    thread_config = {"configurable": {"thread_id": thread_id}}

    with SqliteSaver.from_conn_string(str(checkpoint_path)) as checkpointer:
        backend = HabitTrackerRuntimeBackend(
            s3_client=s3_client,
            bucket_name=bucket_name,
            key_prefix=agent_backend_prefix,
        )
        ensure_habit_tracker_harness_profile(
            model_id=google_model_id,
            summarization_model=summarization_model,
            backend=backend,
        )
        agent = create_deep_agent(
            model=google_model,
            backend=backend,
            memory=["/MEMORY.md"],
            checkpointer=checkpointer,
            system_prompt=build_system_prompt(prompts_dir),
        )
        response = agent.invoke(message_payload, config=thread_config)
        response_text = extract_response_text(response)
        if on_response_ready is not None:
            on_response_ready(response_text)
        
        prune_checkpoint_if_needed(agent, thread_config)

    log_message_trace(
        response["messages"],
        input_cost_per_million=input_cost_per_million,
        cached_input_cost_per_million=cached_input_cost_per_million,
        output_cost_per_million=output_cost_per_million,
    )
    log_token_usage_summary(
        response["messages"],
        input_cost_per_million=input_cost_per_million,
        cached_input_cost_per_million=cached_input_cost_per_million,
        output_cost_per_million=output_cost_per_million,
    )

    return response_text