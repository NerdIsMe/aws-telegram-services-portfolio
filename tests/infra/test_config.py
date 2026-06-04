import infra.config as config


def test_load_deployment_config_uses_shared_bucket_default(monkeypatch):
    monkeypatch.delenv("CDK_DEFAULT_ACCOUNT", raising=False)
    monkeypatch.setenv("CDK_DEFAULT_REGION", "us-east-1")
    monkeypatch.delenv("AWS_REGION", raising=False)
    monkeypatch.delenv("BOT_DATA_BUCKET_NAME", raising=False)
    monkeypatch.delenv("TELEGRAM_BOT_DATA_BUCKET_NAME", raising=False)

    deployment_config = config.load_deployment_config()

    assert deployment_config.telegram_bot_data_bucket_name == "my-telegram-bots-None-us-east-1-an"
    assert deployment_config.telegram_bots_secret_name == "my-telegram/bots"


def test_load_deployment_config_allows_shared_bucket_override(monkeypatch):
    monkeypatch.setenv("CDK_DEFAULT_ACCOUNT", "123456789012")
    monkeypatch.setenv("CDK_DEFAULT_REGION", "us-east-1")
    monkeypatch.setenv("BOT_DATA_BUCKET_NAME", "shared-bucket")
    monkeypatch.delenv("TELEGRAM_BOT_DATA_BUCKET_NAME", raising=False)

    deployment_config = config.load_deployment_config()

    assert deployment_config.telegram_bot_data_bucket_name == "shared-bucket"


def test_load_deployment_config_prefers_explicit_telegram_bucket(monkeypatch):
    monkeypatch.setenv("CDK_DEFAULT_ACCOUNT", "123456789012")
    monkeypatch.setenv("CDK_DEFAULT_REGION", "us-east-1")
    monkeypatch.setenv("BOT_DATA_BUCKET_NAME", "shared-bucket")
    monkeypatch.setenv("TELEGRAM_BOT_DATA_BUCKET_NAME", "telegram-bucket")

    deployment_config = config.load_deployment_config()

    assert deployment_config.telegram_bot_data_bucket_name == "telegram-bucket"