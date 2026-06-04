import json

from aws_cdk import App, Stack, assertions, aws_lambda as _lambda

import services.news_notifications.infra.constructs.lambdas as news_lambdas
import services.news_notifications.infra.constructs.workflows as news_workflows


def _inline_lambda(scope: Stack, construct_id: str) -> _lambda.Function:
    return _lambda.Function(
        scope,
        construct_id,
        runtime=_lambda.Runtime.PYTHON_3_13,
        handler="index.handler",
        code=_lambda.Code.from_inline("def handler(event, context):\n    return event\n"),
    )


def test_build_news_lambdas_uses_expected_entries_and_environment(monkeypatch):
    calls = []

    class FakePythonFunction:
        def __init__(self, scope, construct_id, **kwargs):
            self.scope = scope
            self.construct_id = construct_id
            self.kwargs = kwargs
            calls.append(self)

    monkeypatch.setattr(news_lambdas, "PythonFunction", FakePythonFunction)

    resources = news_lambdas.build_lambdas(object(), "news-bucket")

    assert resources.retrieve_news.kwargs["entry"] == str(
        news_lambdas.NEWS_SERVICE_DIR / "lambdas" / "retrieve_news"
    )
    assert resources.generate_message.kwargs["entry"] == str(
        news_lambdas.NEWS_SERVICE_DIR / "lambdas" / "generate_message"
    )
    assert resources.retrieve_news.kwargs["environment"]["BOT_DATA_BUCKET"] == "news-bucket"
    assert resources.generate_message.kwargs["environment"]["BOT_DATA_BUCKET"] == "news-bucket"
    assert resources.generate_message.kwargs["environment"]["TIMEZONE_NAME"] == "Europe/Brussels"
    assert len(calls) == 2


def test_news_grant_permissions_targets_expected_s3_keys_and_secret():
    class FakeBucket:
        def __init__(self):
            self.read_calls = []
            self.read_write_calls = []

        def grant_read(self, principal, key_pattern):
            self.read_calls.append((principal, key_pattern))

        def grant_read_write(self, principal, key_pattern):
            self.read_write_calls.append((principal, key_pattern))

    class FakeSecret:
        def __init__(self):
            self.read_calls = []

        def grant_read(self, principal):
            self.read_calls.append(principal)

    lambda_resources = news_lambdas.LambdaResources(
        retrieve_news=object(),
        generate_message=object(),
    )
    bucket = FakeBucket()
    secret = FakeSecret()

    news_lambdas.grant_permissions(bucket, secret, lambda_resources)

    assert bucket.read_calls == [(lambda_resources.retrieve_news, "*/rss_feed_sources.json")]
    assert bucket.read_write_calls == [(lambda_resources.generate_message, "*/latest_broadcast.txt")]
    assert secret.read_calls == [lambda_resources.generate_message]


def test_build_scheduled_news_workflow_creates_state_machines_and_schedules():
    app = App()
    stack = Stack(app, "NewsWorkflowTestStack")
    lambda_resources = news_lambdas.LambdaResources(
        retrieve_news=_inline_lambda(stack, "RetrieveNewsLambda"),
        generate_message=_inline_lambda(stack, "GenerateMessageLambda"),
    )
    telegram_bot_lambda = _inline_lambda(stack, "TelegramBotLambda")
    workflow = news_workflows.NewsWorkflowConfig(
        construct_suffix="Taiwan",
        topic="Taiwan News",
        output_language="Traditional Chinese",
        bot_name="taiwan-news-zh-tw-tz-bru",
        source_id_prefix="T",
        headline_count="5 to 7",
    )

    news_workflows.build_scheduled_news_workflow(
        stack,
        workflow,
        lambda_resources,
        telegram_bot_lambda,
    )

    template = assertions.Template.from_stack(stack)
    template_json = json.dumps(template.to_json())

    template.resource_count_is("AWS::StepFunctions::StateMachine", 1)
    template.resource_count_is("AWS::Scheduler::Schedule", 2)
    template.has_resource_properties(
        "AWS::Scheduler::Schedule",
        {
            "ScheduleExpression": "cron(30 7 * * ? *)",
            "ScheduleExpressionTimezone": "Europe/Brussels",
            "Target": {
                "Input": "{\"hours_lookback\":16,\"schedule_name\":\"morning\"}",
            },
        },
    )
    template.has_resource_properties(
        "AWS::Scheduler::Schedule",
        {
            "ScheduleExpression": "cron(30 15 * * ? *)",
            "ScheduleExpressionTimezone": "Europe/Brussels",
            "Target": {
                "Input": "{\"hours_lookback\":8,\"schedule_name\":\"afternoon\"}",
            },
        },
    )
    assert "RetrieveTaiwanNewsTask" in template_json
    assert "GenerateTaiwanMessageTask" in template_json
    assert "InvokeTaiwanTelegramBotTask" in template_json
    assert "$.hours_lookback" in template_json