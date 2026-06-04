from __future__ import annotations

import hashlib
import logging
import os
from datetime import datetime
from datetime import timedelta
from typing import Any
from zoneinfo import ZoneInfo

import boto3


LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
logging.basicConfig(level=LOG_LEVEL)
logging.getLogger().setLevel(LOG_LEVEL)
LOGGER = logging.getLogger(__name__)
LOGGER.setLevel(LOG_LEVEL)

SCHEDULER_CLIENT = boto3.client("scheduler")
DEFAULT_TIMEZONE = os.environ["DEFAULT_TIMEZONE"]
REMINDER_MIN_DELAY_MINUTES = int(os.environ["REMINDER_MIN_DELAY_MINUTES"])
REMINDER_MAX_DELAY_MINUTES = int(os.environ["REMINDER_MAX_DELAY_MINUTES"])
REMINDER_END_HOUR = int(os.environ["REMINDER_END_HOUR"])
REMINDER_SCHEDULE_PREFIX = os.environ["REMINDER_SCHEDULE_PREFIX"]
TIMEZONE = ZoneInfo(DEFAULT_TIMEZONE)


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """Create the next one-time reminder schedule when the local day is still open.

    Args:
        event: Reminder rescheduling payload from the Step Functions workflow.
        context: AWS Lambda context object.

    Returns:
        A summary of the rescheduling outcome.

    Raises:
        KeyError: If the workflow payload is missing required fields.
        ValueError: If the delay bounds are invalid or the invocation timestamp is invalid.
    """
    del context

    invoked_at = _parse_timestamp(event["invoked_at"])
    execution_id = str(event["execution_id"])
    state_machine_arn = str(event["state_machine_arn"])
    scheduler_role_arn = str(event["scheduler_role_arn"])

    delay_minutes = _compute_delay_minutes(execution_id)
    next_run_local = invoked_at.astimezone(TIMEZONE) + timedelta(minutes=delay_minutes)
    cutoff_local = next_run_local.replace(
        hour=REMINDER_END_HOUR,
        minute=0,
        second=0,
        microsecond=0,
    )

    if next_run_local >= cutoff_local:
        LOGGER.info("Skipping follow-up reminder at or after cutoff: %s", next_run_local)
        return {
            "status": "not_scheduled",
            "delay_minutes": delay_minutes,
            "reason": "after_daily_cutoff",
            "next_run_local": next_run_local.isoformat(),
        }

    schedule_name = _build_schedule_name(execution_id, next_run_local)
    LOGGER.info("Creating follow-up reminder schedule %s for %s", schedule_name, next_run_local)
    SCHEDULER_CLIENT.create_schedule(
        Name=schedule_name,
        ClientToken=schedule_name,
        Description=f"Follow-up habit tracker reminder for {next_run_local.isoformat()}",
        ScheduleExpression=f"at({next_run_local.strftime('%Y-%m-%dT%H:%M:%S')})",
        ScheduleExpressionTimezone=DEFAULT_TIMEZONE,
        FlexibleTimeWindow={"Mode": "OFF"},
        ActionAfterCompletion="DELETE",
        Target={
            "Arn": state_machine_arn,
            "RoleArn": scheduler_role_arn,
            "Input": "{}",
        },
    )
    return {
        "status": "scheduled",
        "delay_minutes": delay_minutes,
        "schedule_name": schedule_name,
        "next_run_local": next_run_local.isoformat(),
    }


def _parse_timestamp(value: str) -> datetime:
    """Parse a Step Functions timestamp into an aware datetime.

    Args:
        value: ISO-8601 timestamp string.

    Returns:
        A timezone-aware datetime.

    Raises:
        ValueError: If the timestamp cannot be parsed.
    """
    normalized_value = value.replace("Z", "+00:00")
    parsed_value = datetime.fromisoformat(normalized_value)
    if parsed_value.tzinfo is None:
        raise ValueError("invoked_at must include timezone information")
    return parsed_value


def _compute_delay_minutes(execution_id: str) -> int:
    """Derive a stable pseudo-random follow-up delay from the execution id.

    Args:
        execution_id: Step Functions execution ARN.

    Returns:
        Delay in minutes within the configured inclusive range.

    Raises:
        ValueError: If the configured delay range is invalid.
    """
    if REMINDER_MIN_DELAY_MINUTES > REMINDER_MAX_DELAY_MINUTES:
        raise ValueError(
            "REMINDER_MIN_DELAY_MINUTES cannot exceed REMINDER_MAX_DELAY_MINUTES"
        )

    delay_span = REMINDER_MAX_DELAY_MINUTES - REMINDER_MIN_DELAY_MINUTES + 1
    digest = hashlib.sha256(execution_id.encode("utf-8")).digest()
    stable_value = int.from_bytes(digest[:8], byteorder="big")
    return REMINDER_MIN_DELAY_MINUTES + (stable_value % delay_span)


def _build_schedule_name(execution_id: str, next_run_local: datetime) -> str:
    """Build a stable schedule name for one-time reminder creation.

    Args:
        execution_id: Step Functions execution ARN.
        next_run_local: Scheduled follow-up time in the configured timezone.

    Returns:
        Deterministic schedule name.
    """
    execution_suffix = hashlib.sha256(execution_id.encode("utf-8")).hexdigest()[:10]
    return (
        f"{REMINDER_SCHEDULE_PREFIX}-"
        f"{next_run_local.strftime('%Y%m%d-%H%M%S')}-"
        f"{execution_suffix}"
    )
