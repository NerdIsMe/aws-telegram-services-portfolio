from aws_cdk import (
    Duration,
    TimeZone,
    aws_lambda as _lambda,
    aws_scheduler as scheduler,
    aws_scheduler_targets as scheduler_targets,
    aws_stepfunctions as sfn,
    aws_stepfunctions_tasks as tasks,
)
from constructs import Construct

from services.news_notifications.config import NEWS_SERVICE_CONFIG, NewsWorkflowConfig
from services.news_notifications.infra.constructs.lambdas import LambdaResources


def build_scheduled_news_workflow(
    scope: Construct,
    workflow: NewsWorkflowConfig,
    lambda_resources: LambdaResources,
    telegram_bot_lambda: _lambda.IFunction,
) -> None:
    state_machine = build_news_state_machine(
        scope,
        workflow,
        lambda_resources,
        telegram_bot_lambda,
    )

    build_state_machine_schedule(
        scope,
        state_machine=state_machine,
        construct_id=f"{workflow.construct_suffix}MorningSchedule",
        hour=NEWS_SERVICE_CONFIG.morning_schedule_hour,
        minute=NEWS_SERVICE_CONFIG.morning_schedule_minute,
        schedule_input={
            "hours_lookback": NEWS_SERVICE_CONFIG.morning_lookback_hours,
            "schedule_name": "morning",
        },
    )
    build_state_machine_schedule(
        scope,
        state_machine=state_machine,
        construct_id=f"{workflow.construct_suffix}AfternoonSchedule",
        hour=NEWS_SERVICE_CONFIG.afternoon_schedule_hour,
        minute=NEWS_SERVICE_CONFIG.afternoon_schedule_minute,
        schedule_input={
            "hours_lookback": NEWS_SERVICE_CONFIG.afternoon_lookback_hours,
            "schedule_name": "afternoon",
        },
    )


def build_news_state_machine(
    scope: Construct,
    workflow: NewsWorkflowConfig,
    lambda_resources: LambdaResources,
    telegram_bot_lambda: _lambda.IFunction,
) -> sfn.StateMachine:
    retrieve_news_task = tasks.LambdaInvoke(
        scope,
        f"Retrieve{workflow.construct_suffix}NewsTask",
        lambda_function=lambda_resources.retrieve_news,
        payload=sfn.TaskInput.from_object(
            {
                "bot_name": workflow.bot_name,
                "source_id_prefix": workflow.source_id_prefix,
                "hours_lookback": sfn.JsonPath.number_at("$.hours_lookback"),
                "timezone_name": NEWS_SERVICE_CONFIG.timezone_name,
            }
        ),
        payload_response_only=True,
        result_path="$.news_result",
    )

    generate_message_task = tasks.LambdaInvoke(
        scope,
        f"Generate{workflow.construct_suffix}MessageTask",
        lambda_function=lambda_resources.generate_message,
        payload=sfn.TaskInput.from_object(
            {
                "bot_name": workflow.bot_name,
                "topic": workflow.topic,
                "output_language": workflow.output_language,
                "headline_count": workflow.headline_count,
                "articles": sfn.JsonPath.object_at("$.news_result.articles"),
            }
        ),
        payload_response_only=True,
        result_path="$.llm_result",
    )

    invoke_telegram_bot_task = tasks.LambdaInvoke(
        scope,
        f"Invoke{workflow.construct_suffix}TelegramBotTask",
        lambda_function=telegram_bot_lambda,
        payload=sfn.TaskInput.from_object(
            {
                "bot_name": workflow.bot_name,
                "action": "broadcast",
                "message_text": sfn.JsonPath.string_at("$.llm_result.generatedMessage"),
            }
        ),
        payload_response_only=True,
        result_path="$.telegram_result",
    )

    definition = retrieve_news_task.next(generate_message_task).next(invoke_telegram_bot_task)

    return sfn.StateMachine(
        scope,
        f"{workflow.construct_suffix}NewsStateMachine",
        definition_body=sfn.DefinitionBody.from_chainable(definition),
        timeout=Duration.minutes(10),
    )


def build_state_machine_schedule(
    scope: Construct,
    state_machine: sfn.StateMachine,
    construct_id: str,
    *,
    hour: int,
    minute: int,
    schedule_input: dict[str, str | int],
) -> None:
    scheduler.Schedule(
        scope,
        construct_id,
        schedule=scheduler.ScheduleExpression.cron(
            minute=str(minute),
            hour=str(hour),
            time_zone=TimeZone.of(NEWS_SERVICE_CONFIG.timezone_name),
        ),
        target=scheduler_targets.StepFunctionsStartExecution(
            state_machine,
            input=scheduler.ScheduleTargetInput.from_object(schedule_input),
        ),
    )