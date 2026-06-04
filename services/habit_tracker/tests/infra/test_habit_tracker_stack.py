from __future__ import annotations

import json

import pytest
from aws_cdk import App, Stack, assertions
from aws_cdk import aws_lambda as _lambda, aws_s3 as s3, aws_secretsmanager as secretsmanager

import services.habit_tracker.infra.constructs.habit_tracker_core as habit_tracker_core
import services.habit_tracker.infra.constructs.telegram_webhook_workflow as telegram_webhook_workflow
from services.habit_tracker.config import (
    HABIT_TRACKER_LAMBDA_ROOT,
    HABIT_TRACKER_SYSTEM_PROMPTS_DIR,
    GoogleModelConfig,
    HabitTrackerServiceConfig,
    ScheduledReminderConfig,
)
from services.habit_tracker.infra.habit_tracker_stack import HabitTrackerStack


def _inline_lambda(scope: Stack, construct_id: str) -> _lambda.Function:
    """Create a minimal Lambda for stack integration tests.

    Args:
        scope: The owning stack.
        construct_id: The construct identifier.

    Returns:
        A small inline Lambda function.
    """

    return _lambda.Function(
        scope,
        construct_id,
        runtime=_lambda.Runtime.PYTHON_3_13,
        handler="index.handler",
        code=_lambda.Code.from_inline("def handler(event, context):\n    return event\n"),
    )


def build_stack() -> HabitTrackerStack:
    """Create a habit-tracker stack wired to shared resources.

    Returns:
        A synthesized habit tracker service stack.
    """

    app = App()
    shared_stack = Stack(app, "SharedInterfacesStack")
    data_bucket = s3.Bucket(shared_stack, "DataBucket")
    gemini_secret = secretsmanager.Secret(shared_stack, "GeminiSecret")
    telegram_bots_secret = secretsmanager.Secret(shared_stack, "TelegramBotsSecret")
    telegram_bot_lambda = _inline_lambda(shared_stack, "TelegramBotLambda")

    class FakePythonFunction(_lambda.Function):
        def __init__(self, scope, construct_id, **kwargs):
            environment = kwargs.get("environment")
            super().__init__(
                scope,
                construct_id,
                runtime=kwargs["runtime"],
                handler="index.handler",
                code=_lambda.Code.from_inline(
                    "def handler(event, context):\n    return event\n"
                ),
                function_name=kwargs.get("function_name"),
                timeout=kwargs.get("timeout"),
                memory_size=kwargs.get("memory_size"),
                environment=environment,
            )

    habit_tracker_core.PythonFunction = FakePythonFunction
    telegram_webhook_workflow.PythonFunction = FakePythonFunction

    return HabitTrackerStack(
        app,
        "TestHabitTrackerStack",
        data_bucket=data_bucket,
        gemini_secret=gemini_secret,
        telegram_bot_lambda=telegram_bot_lambda,
        telegram_bots_secret=telegram_bots_secret,
        service_config=HabitTrackerServiceConfig(
            python_runtime=_lambda.Runtime.PYTHON_3_13,
            data_prefix="habit-tracker/",
            personal_account_s3_key="personal_account.json",
            secret_key="habit_tracker_api_key",
            default_timezone="Europe/Brussels",
            telegram_bot_name="habit-tracker",
            telegram_webhook_secret="secret",
            google_model=GoogleModelConfig(
                model_id="gemini-3.1-flash-lite-preview",
                input_cost_per_million=0.25,
                cached_input_cost_per_million=0.025,
                output_cost_per_million=1.5,
            ),
            scheduled_reminder=ScheduledReminderConfig(
                starter_hour="07",
                starter_minute="45",
                starter_flexible_window_minutes=30,
                min_delay_minutes=40,
                max_delay_minutes=60,
                end_hour=23,
            ),
            lambda_root=HABIT_TRACKER_LAMBDA_ROOT,
            system_prompts_dir=HABIT_TRACKER_SYSTEM_PROMPTS_DIR,
        ),
    )


@pytest.fixture(scope="module")
def template() -> assertions.Template:
    """Build the CloudFormation template once for this module.

    Returns:
        The synthesized CDK assertions template.
    """

    monkeypatch = pytest.MonkeyPatch()
    original_core_python_function = habit_tracker_core.PythonFunction
    original_webhook_python_function = telegram_webhook_workflow.PythonFunction
    try:
        return assertions.Template.from_stack(build_stack())
    finally:
        monkeypatch.setattr(habit_tracker_core, "PythonFunction", original_core_python_function)
        monkeypatch.setattr(
            telegram_webhook_workflow, "PythonFunction", original_webhook_python_function
        )
        monkeypatch.undo()


def _render_definition_string(node: object) -> str:
    """Render a joined DefinitionString fragment into a plain string.

    Args:
        node: A DefinitionString node from the synthesized template.

    Returns:
        The flattened string representation.
    """

    if isinstance(node, str):
        return node
    if isinstance(node, dict) and "Fn::Join" in node:
        delimiter, parts = node["Fn::Join"]
        return delimiter.join(_render_definition_string(part) for part in parts)
    return ""


def test_stack_reuses_shared_resources_without_owning_bucket_or_secret(
    template: assertions.Template,
) -> None:
    template.resource_count_is("AWS::S3::Bucket", 0)
    template.resource_count_is("AWS::SecretsManager::Secret", 0)


def test_stack_adds_scheduled_reminder_workflow_and_schedules(
    template: assertions.Template,
) -> None:
    template.resource_count_is("AWS::StepFunctions::StateMachine", 2)
    template.resource_count_is("AWS::Scheduler::Schedule", 1)

    state_machines = template.find_resources("AWS::StepFunctions::StateMachine")
    assert all(
        "StateMachineName" not in resource["Properties"]
        for resource in state_machines.values()
    )

    schedules = template.find_resources("AWS::Scheduler::Schedule")
    maximum_windows = sorted(
        resource["Properties"]["FlexibleTimeWindow"]["MaximumWindowInMinutes"]
        for resource in schedules.values()
    )
    schedule_expressions = {
        resource["Properties"]["ScheduleExpression"] for resource in schedules.values()
    }
    timezones = {
        resource["Properties"]["ScheduleExpressionTimezone"] for resource in schedules.values()
    }

    assert maximum_windows == [30]
    assert timezones == {"Europe/Brussels"}
    assert all("Name" not in resource["Properties"] for resource in schedules.values())
    assert schedule_expressions == {"cron(45 07 * * ? *)"}

    scheduled_reminder_definition = next(
        resource["Properties"]["DefinitionString"]
        for resource in state_machines.values()
        if '"InvokeScheduledReminderAgent":{"Next":"ShouldSendScheduledReminder"' in (
            _render_definition_string(resource["Properties"]["DefinitionString"])
        )
    )
    definition_string = _render_definition_string(scheduled_reminder_definition)

    assert '"InvokeScheduledReminderAgent":{"Next":"ShouldSendScheduledReminder"' in (
        definition_string
    )
    assert 'states:::lambda:invoke.waitForTaskToken' in definition_string
    assert '"task_token.$":"$$.Task.Token"' in definition_string
    assert '"ScheduleNextScheduledReminder":{"End":true' in definition_string


def test_stack_passes_google_model_and_reminder_env_vars(
    template: assertions.Template,
) -> None:
    lambda_functions = template.find_resources("AWS::Lambda::Function")
    habit_tracker_function = next(
        resource
        for resource in lambda_functions.values()
        if resource["Properties"]["Environment"]["Variables"].get("GOOGLE_MODEL_ID")
        == "gemini-3.1-flash-lite-preview"
    )
    reminder_function = next(
        resource
        for resource in lambda_functions.values()
        if resource["Properties"]["Environment"]["Variables"].get("REMINDER_MIN_DELAY_MINUTES")
        == "40"
    )

    assert all(
        "FunctionName" not in resource["Properties"]
        for resource in lambda_functions.values()
    )

    habit_tracker_env = habit_tracker_function["Properties"]["Environment"]["Variables"]
    reminder_env = reminder_function["Properties"]["Environment"]["Variables"]

    assert habit_tracker_env["GOOGLE_MODEL_ID"] == "gemini-3.1-flash-lite-preview"
    assert habit_tracker_env["GOOGLE_MODEL_INPUT_COST_PER_MILLION"] == "0.25"
    assert habit_tracker_env["GOOGLE_MODEL_CACHED_INPUT_COST_PER_MILLION"] == "0.025"
    assert habit_tracker_env["GOOGLE_MODEL_OUTPUT_COST_PER_MILLION"] == "1.5"
    assert reminder_env["DEFAULT_TIMEZONE"] == "Europe/Brussels"
    assert reminder_env["REMINDER_MIN_DELAY_MINUTES"] == "40"
    assert reminder_env["REMINDER_MAX_DELAY_MINUTES"] == "60"
    assert reminder_env["REMINDER_END_HOUR"] == "23"


def test_stack_deploys_only_system_prompts_assets(template: assertions.Template) -> None:
    deployments = template.find_resources("Custom::CDKBucketDeployment")

    assert len(deployments) == 1

    deployment_properties = next(iter(deployments.values()))["Properties"]

    assert deployment_properties["DestinationBucketKeyPrefix"] == (
        "habit-tracker/system_prompts"
    )
    assert "system_prompts" in json.dumps(deployment_properties)
    assert "agent_backend" not in json.dumps(deployment_properties)