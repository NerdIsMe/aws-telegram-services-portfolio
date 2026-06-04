from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

import boto3

from habit_tracker_agent_runtime import invoke_habit_tracker_agent
from models import InvocationRequest
from utils import AgentBusyError
from utils import ensure_runtime_state
from utils import load_google_api_key
from utils import persist_runtime_state
from utils import send_step_functions_task_failure
from utils import send_step_functions_task_success
from utils import s3_write_lock
from utils import warm_prompt_cache


LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
logging.basicConfig(level=LOG_LEVEL)
logging.getLogger().setLevel(LOG_LEVEL)
LOGGER = logging.getLogger(__name__)
LOGGER.setLevel(LOG_LEVEL)

S3_BUCKET_NAME = os.environ["S3_BUCKET_NAME"]
S3_PREFIX = os.environ["S3_PREFIX"]
SECRETS_MANAGER_SECRET_NAME = os.environ["SECRETS_MANAGER_SECRET_NAME"]
SECRETS_MANAGER_SECRET_KEY = os.environ["SECRETS_MANAGER_SECRET_KEY"]
GOOGLE_MODEL_ID = os.environ["GOOGLE_MODEL_ID"]
GOOGLE_MODEL_INPUT_COST_PER_MILLION = float(os.environ["GOOGLE_MODEL_INPUT_COST_PER_MILLION"])
GOOGLE_MODEL_CACHED_INPUT_COST_PER_MILLION = float(
    os.environ["GOOGLE_MODEL_CACHED_INPUT_COST_PER_MILLION"]
)
GOOGLE_MODEL_OUTPUT_COST_PER_MILLION = float(os.environ["GOOGLE_MODEL_OUTPUT_COST_PER_MILLION"])
DEFAULT_TIMEZONE = os.getenv("DEFAULT_TIMEZONE", "Europe/Brussels")

TMP_ROOT = Path("/tmp/habit-tracker")
CHECKPOINT_PATH = TMP_ROOT / "checkpointer.sqlite"
PROMPTS_DIR = TMP_ROOT / "system_prompts"

NORMALIZED_S3_PREFIX = S3_PREFIX.strip("/")
S3_PREFIX_ROOT = "" if not NORMALIZED_S3_PREFIX else f"{NORMALIZED_S3_PREFIX}/"
CHECKPOINT_KEY = f"{S3_PREFIX_ROOT}checkpointer.sqlite"
AGENT_BACKEND_PREFIX = f"{S3_PREFIX_ROOT}agent_backend/"
PROMPTS_PREFIX = f"{S3_PREFIX_ROOT}system_prompts/"
WRITE_LOCK_KEY = f"{S3_PREFIX_ROOT}write.lock.json"
WRITE_LOCK_EXPIRY_SECONDS = int(os.getenv("WRITE_LOCK_EXPIRY_SECONDS", "120"))
AGENT_BUSY_MESSAGE = (
    "The agent is currently processing a previous message. "
    "Please wait a moment and try again."
)

AWS_SESSION = boto3.session.Session()
S3_CLIENT = AWS_SESSION.client("s3")
SECRETS_CLIENT = AWS_SESSION.client("secretsmanager")
STEPFUNCTIONS_CLIENT = AWS_SESSION.client("stepfunctions")


GOOGLE_API_KEY = load_google_api_key(
    secrets_client=SECRETS_CLIENT,
    secret_name=SECRETS_MANAGER_SECRET_NAME,
    secret_key=SECRETS_MANAGER_SECRET_KEY,
)
warm_prompt_cache(
    s3_client=S3_CLIENT,
    bucket_name=S3_BUCKET_NAME,
    prompts_prefix=PROMPTS_PREFIX,
    tmp_root=TMP_ROOT,
    prompts_dir=PROMPTS_DIR,
)


def build_callback_output(request: InvocationRequest, response: str) -> dict[str, Any]:
    """Builds the Step Functions callback payload for downstream delivery."""
    if request.mode == "scheduled_reminder" and response == "[skip reminder]":
        return {"status": "skipped"}

    return {
        "status": "deliver",
        "delivery": {
            "bot_name": request.bot_name,
            "action": "send_message_to_chat",
            "telegram_user_id": request.telegram_user_id,
            "telegram_chat_id": request.telegram_chat_id,
            "message_text": response,
        },
    }


def lambda_handler(event: Any, context: Any) -> str:
    """Runs the habit tracker agent for a direct Lambda invocation.

    Args:
        event: A JSON object containing `message` and `thread_id`.
        context: The AWS Lambda context object.

    Returns:
        The agent response as pure text.
    """
    del context
    request = InvocationRequest.model_validate(event)
    callback_completed = False

    def send_callback(response: str) -> None:
        nonlocal callback_completed
        if request.task_token is None:
            return
        send_step_functions_task_success(
            STEPFUNCTIONS_CLIENT,
            task_token=request.task_token,
            output=build_callback_output(request, response),
        )
        callback_completed = True

    LOGGER.info("Received habit tracker request for thread_id=%s", request.thread_id)
    try:
        with s3_write_lock(
            s3_client=S3_CLIENT,
            bucket_name=S3_BUCKET_NAME,
            lock_key=WRITE_LOCK_KEY,
            expiry_seconds=WRITE_LOCK_EXPIRY_SECONDS,
        ):
            LOGGER.info("Syncing habit tracker runtime state")
            ensure_runtime_state(
                s3_client=S3_CLIENT,
                bucket_name=S3_BUCKET_NAME,
                checkpoint_key=CHECKPOINT_KEY,
                prompts_prefix=PROMPTS_PREFIX,
                tmp_root=TMP_ROOT,
                checkpoint_path=CHECKPOINT_PATH,
                prompts_dir=PROMPTS_DIR,
            )
            response = invoke_habit_tracker_agent(
                message=request.message,
                google_api_key=GOOGLE_API_KEY,
                google_model_id=GOOGLE_MODEL_ID,
                input_cost_per_million=GOOGLE_MODEL_INPUT_COST_PER_MILLION,
                cached_input_cost_per_million=GOOGLE_MODEL_CACHED_INPUT_COST_PER_MILLION,
                output_cost_per_million=GOOGLE_MODEL_OUTPUT_COST_PER_MILLION,
                thread_id=request.thread_id,
                default_timezone=DEFAULT_TIMEZONE,
                s3_client=S3_CLIENT,
                bucket_name=S3_BUCKET_NAME,
                agent_backend_prefix=AGENT_BACKEND_PREFIX,
                checkpoint_path=CHECKPOINT_PATH,
                prompts_dir=PROMPTS_DIR,
                on_response_ready=send_callback,
            )
            LOGGER.info("Persisting habit tracker runtime state")
            persist_runtime_state(
                s3_client=S3_CLIENT,
                bucket_name=S3_BUCKET_NAME,
                checkpoint_key=CHECKPOINT_KEY,
                checkpoint_path=CHECKPOINT_PATH,
            )
            LOGGER.info("Completed habit tracker request for thread_id=%s", request.thread_id)
            return response
    except AgentBusyError:
        LOGGER.warning("Agent write lock is still active")
        if request.task_token is not None:
            send_step_functions_task_failure(
                STEPFUNCTIONS_CLIENT,
                task_token=request.task_token,
                error="AgentBusyError",
                cause=AGENT_BUSY_MESSAGE,
            )
        return AGENT_BUSY_MESSAGE
    except Exception as exc:
        if request.task_token is not None and not callback_completed:
            send_step_functions_task_failure(
                STEPFUNCTIONS_CLIENT,
                task_token=request.task_token,
                error=type(exc).__name__,
                cause=str(exc),
            )
            raise
        raise