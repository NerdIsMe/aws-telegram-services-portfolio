import aws_cdk as cdk

import app as news_bots_app


def test_build_app_registers_shared_and_service_stacks(monkeypatch) -> None:
    class FakeSharedInfraStack(cdk.Stack):
        def __init__(self, scope, construct_id, **kwargs):
            kwargs.pop("deployment_config")
            super().__init__(scope, construct_id, **kwargs)
            self.telegram_bot_data_bucket = object()
            self.gemini_secret = object()
            self.telegram_bot_lambda = object()

    def fake_init_stack(app, *, environment, data_bucket, gemini_secret, telegram_bot_lambda):
        del environment, data_bucket, gemini_secret, telegram_bot_lambda
        cdk.Stack(app, "HabitTrackerStack")

    def fake_news_stack(app, *, environment, data_bucket, gemini_secret, telegram_bot_lambda):
        del environment, data_bucket, gemini_secret, telegram_bot_lambda
        cdk.Stack(app, "NewsNotificationsStack")

    def fake_stock_stack(app, *, environment, data_bucket, gemini_secret, telegram_bot_lambda):
        del environment, data_bucket, gemini_secret, telegram_bot_lambda
        cdk.Stack(app, "StocksNotificationsStack")

    monkeypatch.setenv("CDK_DEFAULT_ACCOUNT", "123456789012")
    monkeypatch.setenv("CDK_DEFAULT_REGION", "us-east-1")
    monkeypatch.setattr(news_bots_app, "SharedInfraStack", FakeSharedInfraStack)
    monkeypatch.setattr(news_bots_app.habit_tracker_service, "init_stack", fake_init_stack)
    monkeypatch.setattr(news_bots_app.news_service, "init_stack", fake_news_stack)
    monkeypatch.setattr(news_bots_app.stock_service, "init_stack", fake_stock_stack)

    cdk_app = news_bots_app.build_app()

    assert cdk_app.node.try_find_child("SharedInfraStack") is not None
    assert cdk_app.node.try_find_child("HabitTrackerStack") is not None
    assert cdk_app.node.try_find_child("NewsNotificationsStack") is not None
    assert cdk_app.node.try_find_child("StocksNotificationsStack") is not None


def test_enabled_services_registry_matches_expected_stacks() -> None:
    assert [service_name for service_name, _ in news_bots_app.ENABLED_SERVICES] == [
        "habit_tracker",
        "news",
        "stock",
    ]