import json

from aws_cdk import App, Stack, assertions, aws_lambda as _lambda

import services.stocks_notifications.infra.constructs.lambdas as stock_lambdas
import services.stocks_notifications.infra.constructs.workflows as stock_workflows


def _inline_lambda(scope: Stack, construct_id: str) -> _lambda.Function:
    return _lambda.Function(
        scope,
        construct_id,
        runtime=_lambda.Runtime.PYTHON_3_13,
        handler="index.handler",
        code=_lambda.Code.from_inline("def handler(event, context):\n    return event\n"),
    )


def test_build_stock_lambdas_uses_expected_entries_and_environment(monkeypatch):
    calls = []

    class FakePythonFunction:
        def __init__(self, scope, construct_id, **kwargs):
            self.scope = scope
            self.construct_id = construct_id
            self.kwargs = kwargs
            calls.append(self)

    monkeypatch.setattr(stock_lambdas, "PythonFunction", FakePythonFunction)

    resources = stock_lambdas.build_lambdas(object(), "stock-bucket")

    assert resources.retrieve_exchange_rates.kwargs["entry"] == str(
        stock_lambdas.STOCK_SERVICE_DIR / "lambdas" / "retrieve_tw_exchange_rates"
    )
    assert resources.retrieve_market_indices.kwargs["entry"] == str(
        stock_lambdas.STOCK_SERVICE_DIR / "lambdas" / "retrieve_tw_market_indices"
    )
    assert resources.retrieve_stocks.kwargs["entry"] == str(
        stock_lambdas.STOCK_SERVICE_DIR / "lambdas" / "retrieve_tw_stocks"
    )
    assert resources.generate_message.kwargs["entry"] == str(
        stock_lambdas.STOCK_SERVICE_DIR / "lambdas" / "invoke_llm_to_generate_msg"
    )
    assert resources.retrieve_exchange_rates.kwargs["environment"]["DATA_BUCKET_NAME"] == "stock-bucket"
    assert resources.retrieve_market_indices.kwargs["environment"]["DATA_BUCKET_NAME"] == "stock-bucket"
    assert resources.retrieve_stocks.kwargs["environment"]["DATA_BUCKET_NAME"] == "stock-bucket"
    assert resources.generate_message.kwargs["environment"]["MODEL_ID"] == "models/gemma-4-31b-it"
    assert len(calls) == 4


def test_stock_grant_permissions_targets_required_list_prefix_and_secret():
    class FakeBucket:
        def __init__(self):
            self.read_calls = []

        def grant_read(self, principal, key_pattern):
            self.read_calls.append((principal, key_pattern))

    class FakeSecret:
        def __init__(self):
            self.read_calls = []

        def grant_read(self, principal):
            self.read_calls.append(principal)

    lambda_resources = stock_lambdas.LambdaResources(
        retrieve_exchange_rates=object(),
        retrieve_market_indices=object(),
        retrieve_stocks=object(),
        generate_message=object(),
    )
    bucket = FakeBucket()
    secret = FakeSecret()

    stock_lambdas.grant_permissions(bucket, secret, lambda_resources)

    assert bucket.read_calls == [
        (lambda_resources.retrieve_exchange_rates, stock_lambdas.REQUIRED_LISTS_PREFIX),
        (lambda_resources.retrieve_market_indices, stock_lambdas.REQUIRED_LISTS_PREFIX),
        (lambda_resources.retrieve_stocks, stock_lambdas.REQUIRED_LISTS_PREFIX),
    ]
    assert secret.read_calls == [lambda_resources.generate_message]


def test_stock_workflows_create_state_machines_and_rules():
    app = App()
    stack = Stack(app, "StockWorkflowTestStack")
    lambda_resources = stock_lambdas.LambdaResources(
        retrieve_exchange_rates=_inline_lambda(stack, "RetrieveExchangeRatesLambda"),
        retrieve_market_indices=_inline_lambda(stack, "RetrieveMarketIndicesLambda"),
        retrieve_stocks=_inline_lambda(stack, "RetrieveStocksLambda"),
        generate_message=_inline_lambda(stack, "GenerateMessageLambda"),
    )
    telegram_bot_lambda = _inline_lambda(stack, "TelegramBotLambda")

    tw_state_machine = stock_workflows.build_tw_state_machine(
        stack,
        lambda_resources,
        telegram_bot_lambda,
    )
    us_state_machine = stock_workflows.build_us_market_indices_state_machine(
        stack,
        lambda_resources,
        telegram_bot_lambda,
    )
    stock_workflows.build_schedules(
        stack,
        tw_state_machine,
        us_state_machine,
        telegram_bot_lambda,
    )

    template = assertions.Template.from_stack(stack)
    template_json = json.dumps(template.to_json())

    template.resource_count_is("AWS::StepFunctions::StateMachine", 2)
    template.resource_count_is("AWS::Events::Rule", 0)
    template.resource_count_is("AWS::Scheduler::Schedule", 2)
    template.has_resource_properties(
        "AWS::Scheduler::Schedule",
        {
            "ScheduleExpression": "cron(0 8 ? * MON-FRI *)",
            "ScheduleExpressionTimezone": "Europe/Brussels",
        },
    )
    template.has_resource_properties(
        "AWS::Scheduler::Schedule",
        {
            "ScheduleExpression": "cron(10 16 ? * MON-FRI *)",
            "ScheduleExpressionTimezone": "America/New_York",
        },
    )
    assert "RetrieveMarketDataInParallel" in template_json
    assert "InvokeLlmToGenerateMsgTask" in template_json
    assert "InvokeTelegramBotTask" in template_json
    assert "RetrieveUsMarketIndicesTask" in template_json
    assert "InvokeLlmToGenerateUsMsgTask" in template_json
    assert "InvokeTelegramBotUsTask" in template_json