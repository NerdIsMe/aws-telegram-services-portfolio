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

from services.stocks_notifications.config import STOCK_SERVICE_CONFIG
from services.stocks_notifications.infra.constructs.lambdas import LambdaResources


def build_tw_state_machine(
    scope: Construct,
    lambda_resources: LambdaResources,
    telegram_bot_lambda: _lambda.IFunction,
) -> sfn.StateMachine:
    retrieve_exchange_rates_task = tasks.LambdaInvoke(
        scope,
        "RetrieveTwExchangeRatesTask",
        lambda_function=lambda_resources.retrieve_exchange_rates,
        payload=sfn.TaskInput.from_object(
            {"required_list_key": STOCK_SERVICE_CONFIG.tw_exchange_rates_required_list_key}
        ),
        payload_response_only=True,
        result_path="$.exchange_rates",
    )

    retrieve_market_indices_task = tasks.LambdaInvoke(
        scope,
        "RetrieveTwMarketIndicesTask",
        lambda_function=lambda_resources.retrieve_market_indices,
        payload=sfn.TaskInput.from_object(
            {"required_list_key": STOCK_SERVICE_CONFIG.tw_market_indices_required_list_key}
        ),
        payload_response_only=True,
        result_path="$.market_indices",
    )

    retrieve_stocks_task = tasks.LambdaInvoke(
        scope,
        "RetrieveTwStocksTask",
        lambda_function=lambda_resources.retrieve_stocks,
        payload=sfn.TaskInput.from_object(
            {"required_list_key": STOCK_SERVICE_CONFIG.tw_stocks_required_list_key}
        ),
        payload_response_only=True,
        result_path="$.stock_prices",
    )

    generate_message_task = tasks.LambdaInvoke(
        scope,
        "InvokeLlmToGenerateMsgTask",
        lambda_function=lambda_resources.generate_message,
        payload=sfn.TaskInput.from_object(
            {
                "timezone": STOCK_SERVICE_CONFIG.taipei_timezone,
                "exchange_rates": sfn.JsonPath.object_at("$.exchange_rates"),
                "market_indices": sfn.JsonPath.object_at("$.market_indices"),
                "stock_prices": sfn.JsonPath.object_at("$.stock_prices"),
            }
        ),
        payload_response_only=True,
        result_path="$.llm_result",
    )

    invoke_telegram_bot_task = tasks.LambdaInvoke(
        scope,
        "InvokeTelegramBotTask",
        lambda_function=telegram_bot_lambda,
        payload=sfn.TaskInput.from_object(
            {
                "bot_name": STOCK_SERVICE_CONFIG.bot_name,
                "action": "broadcast",
                "message_text": sfn.JsonPath.string_at("$.llm_result.generatedMessage"),
            }
        ),
        payload_response_only=True,
        result_path="$.telegram_result",
    )

    retrieval_tasks = sfn.Parallel(
        scope,
        "RetrieveMarketDataInParallel",
        result_selector={
            "exchange_rates.$": "$[0].exchange_rates",
            "market_indices.$": "$[1].market_indices",
            "stock_prices.$": "$[2].stock_prices",
        },
        result_path="$",
    )
    retrieval_tasks.branch(retrieve_exchange_rates_task)
    retrieval_tasks.branch(retrieve_market_indices_task)
    retrieval_tasks.branch(retrieve_stocks_task)

    definition = retrieval_tasks.next(generate_message_task).next(invoke_telegram_bot_task)

    return sfn.StateMachine(
        scope,
        "TwMarketStateMachine",
        definition_body=sfn.DefinitionBody.from_chainable(definition),
        timeout=Duration.minutes(5),
    )


def build_us_market_indices_state_machine(
    scope: Construct,
    lambda_resources: LambdaResources,
    telegram_bot_lambda: _lambda.IFunction,
) -> sfn.StateMachine:
    retrieve_us_market_indices_task = tasks.LambdaInvoke(
        scope,
        "RetrieveUsMarketIndicesTask",
        lambda_function=lambda_resources.retrieve_market_indices,
        payload=sfn.TaskInput.from_object(
            {"required_list_key": STOCK_SERVICE_CONFIG.us_market_indices_required_list_key}
        ),
        payload_response_only=True,
        result_path="$.market_indices",
    )

    generate_us_message_task = tasks.LambdaInvoke(
        scope,
        "InvokeLlmToGenerateUsMsgTask",
        lambda_function=lambda_resources.generate_message,
        payload=sfn.TaskInput.from_object(
            {
                "timezone": STOCK_SERVICE_CONFIG.new_york_timezone,
                "market_indices": sfn.JsonPath.object_at("$.market_indices"),
            }
        ),
        payload_response_only=True,
        result_path="$.llm_result",
    )

    invoke_telegram_bot_task = tasks.LambdaInvoke(
        scope,
        "InvokeTelegramBotUsTask",
        lambda_function=telegram_bot_lambda,
        payload=sfn.TaskInput.from_object(
            {
                "bot_name": STOCK_SERVICE_CONFIG.bot_name,
                "action": "broadcast",
                "message_text": sfn.JsonPath.string_at("$.llm_result.generatedMessage"),
            }
        ),
        payload_response_only=True,
        result_path="$.telegram_result",
    )

    definition = retrieve_us_market_indices_task.next(generate_us_message_task).next(invoke_telegram_bot_task)

    return sfn.StateMachine(
        scope,
        "UsMarketIndicesStateMachine",
        definition_body=sfn.DefinitionBody.from_chainable(definition),
        timeout=Duration.minutes(5),
    )


def build_schedules(
    scope: Construct,
    tw_state_machine: sfn.StateMachine,
    us_state_machine: sfn.StateMachine,
    telegram_bot_lambda: _lambda.IFunction,
) -> None:
    build_state_machine_schedule(
        scope,
        construct_id="TwWeekdayMorningSchedule",
        state_machine=tw_state_machine,
        hour=STOCK_SERVICE_CONFIG.tw_schedule_hour,
        minute=STOCK_SERVICE_CONFIG.tw_schedule_minute,
        time_zone=STOCK_SERVICE_CONFIG.tw_schedule_timezone,
        week_day="MON-FRI",
    )

    build_state_machine_schedule(
        scope,
        construct_id="UsWeekdayNightSchedule",
        state_machine=us_state_machine,
        hour=STOCK_SERVICE_CONFIG.us_schedule_hour,
        minute=STOCK_SERVICE_CONFIG.us_schedule_minute,
        time_zone=STOCK_SERVICE_CONFIG.us_schedule_timezone,
        week_day="MON-FRI",
    )


def build_state_machine_schedule(
    scope: Construct,
    *,
    construct_id: str,
    state_machine: sfn.StateMachine,
    hour: int,
    minute: int,
    time_zone: str,
    week_day: str | None = None,
) -> None:
    """Create a scheduler target for a Step Functions state machine."""

    scheduler.Schedule(
        scope,
        construct_id,
        schedule=scheduler.ScheduleExpression.cron(
            minute=str(minute),
            hour=str(hour),
            week_day=week_day,
            time_zone=TimeZone.of(time_zone),
        ),
        target=scheduler_targets.StepFunctionsStartExecution(
            state_machine,
            input=scheduler.ScheduleTargetInput.from_object({}),
        ),
    )