from __future__ import annotations

import hashlib
import importlib.util
import sys
from datetime import datetime
from types import ModuleType
from types import SimpleNamespace

import pytest

from services.habit_tracker.config import HABIT_TRACKER_LAMBDA_ROOT


LAMBDA_DIR = HABIT_TRACKER_LAMBDA_ROOT / "scheduled-reminder-reschedule"
if str(LAMBDA_DIR) not in sys.path:
    sys.path.insert(0, str(LAMBDA_DIR))


class FakeSchedulerClient:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    def create_schedule(self, **kwargs: object) -> dict[str, object]:
        self.calls.append(kwargs)
        return {
            "ScheduleArn": "arn:aws:scheduler:us-east-1:123456789012:schedule/default/test"
        }


def build_fake_boto3_module(scheduler_client: FakeSchedulerClient) -> ModuleType:
    fake_boto3 = ModuleType("boto3")
    fake_boto3.client = lambda service_name: _build_client(service_name, scheduler_client)
    return fake_boto3


def _build_client(service_name: str, scheduler_client: FakeSchedulerClient) -> object:
    if service_name != "scheduler":
        raise AssertionError(f"Unexpected service name: {service_name}")
    return scheduler_client


def load_lambda_function(
    monkeypatch: pytest.MonkeyPatch,
    scheduler_client: FakeSchedulerClient,
):
    monkeypatch.setenv("DEFAULT_TIMEZONE", "Europe/Brussels")
    monkeypatch.setenv("REMINDER_MIN_DELAY_MINUTES", "40")
    monkeypatch.setenv("REMINDER_MAX_DELAY_MINUTES", "60")
    monkeypatch.setenv("REMINDER_END_HOUR", "23")
    monkeypatch.setenv("REMINDER_SCHEDULE_PREFIX", "habit-tracker-reminder-next")
    monkeypatch.setitem(sys.modules, "boto3", build_fake_boto3_module(scheduler_client))
    module_name = "scheduled_reminder_reschedule_lambda_function"
    sys.modules.pop(module_name, None)
    spec = importlib.util.spec_from_file_location(
        module_name,
        LAMBDA_DIR / "lambda_function.py",
    )
    if spec is None or spec.loader is None:
        raise AssertionError("Failed to build module spec for reschedule lambda")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def _expected_delay(execution_id: str) -> int:
    digest = hashlib.sha256(execution_id.encode("utf-8")).digest()
    stable_value = int.from_bytes(digest[:8], byteorder="big")
    return 40 + (stable_value % 21)


def test_lambda_handler_creates_follow_up_schedule(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scheduler_client = FakeSchedulerClient()
    lambda_function = load_lambda_function(monkeypatch, scheduler_client)
    event = {
        "invoked_at": "2026-05-15T08:15:00+00:00",
        "execution_id": "arn:aws:states:us-east-1:123456789012:execution:habit-tracker:run-1",
        "state_machine_arn": "arn:aws:states:us-east-1:123456789012:stateMachine:habit-tracker-scheduled-reminder-workflow",
        "scheduler_role_arn": "arn:aws:iam::123456789012:role/reminder-scheduler-role",
    }

    result = lambda_function.lambda_handler(event, SimpleNamespace())

    assert result["status"] == "scheduled"
    assert result["delay_minutes"] == _expected_delay(event["execution_id"])
    assert len(scheduler_client.calls) == 1

    created_schedule = scheduler_client.calls[0]
    next_run_local = datetime.fromisoformat(result["next_run_local"])

    assert created_schedule["Name"] == result["schedule_name"]
    assert created_schedule["ClientToken"] == result["schedule_name"]
    assert created_schedule["ActionAfterCompletion"] == "DELETE"
    assert created_schedule["ScheduleExpressionTimezone"] == "Europe/Brussels"
    assert created_schedule["ScheduleExpression"] == (
        f"at({next_run_local.strftime('%Y-%m-%dT%H:%M:%S')})"
    )
    assert created_schedule["FlexibleTimeWindow"] == {"Mode": "OFF"}
    assert created_schedule["Target"] == {
        "Arn": event["state_machine_arn"],
        "RoleArn": event["scheduler_role_arn"],
        "Input": "{}",
    }


def test_lambda_handler_skips_follow_up_after_cutoff(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scheduler_client = FakeSchedulerClient()
    lambda_function = load_lambda_function(monkeypatch, scheduler_client)
    event = {
        "invoked_at": "2026-05-15T20:55:00+00:00",
        "execution_id": "arn:aws:states:us-east-1:123456789012:execution:habit-tracker:run-2",
        "state_machine_arn": "arn:aws:states:us-east-1:123456789012:stateMachine:habit-tracker-scheduled-reminder-workflow",
        "scheduler_role_arn": "arn:aws:iam::123456789012:role/reminder-scheduler-role",
    }

    result = lambda_function.lambda_handler(event, SimpleNamespace())

    assert result["status"] == "not_scheduled"
    assert result["reason"] == "after_daily_cutoff"
    assert len(scheduler_client.calls) == 0


def test_lambda_handler_requires_timezone_aware_timestamp(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scheduler_client = FakeSchedulerClient()
    lambda_function = load_lambda_function(monkeypatch, scheduler_client)
    event = {
        "invoked_at": "2026-05-15T08:15:00",
        "execution_id": "arn:aws:states:us-east-1:123456789012:execution:habit-tracker:run-3",
        "state_machine_arn": "arn:aws:states:us-east-1:123456789012:stateMachine:habit-tracker-scheduled-reminder-workflow",
        "scheduler_role_arn": "arn:aws:iam::123456789012:role/reminder-scheduler-role",
    }

    with pytest.raises(ValueError, match="timezone information"):
        lambda_function.lambda_handler(event, SimpleNamespace())