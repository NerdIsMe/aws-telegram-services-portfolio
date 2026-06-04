"""Stock service package."""

import aws_cdk as cdk
from aws_cdk import aws_lambda as _lambda, aws_s3 as s3, aws_secretsmanager as secretsmanager

from services.stocks_notifications.infra.stocks_notifications_stack import StocksNotificationsStack


def init_stack(
	app: cdk.App,
	*,
	environment: cdk.Environment,
	data_bucket: s3.IBucket,
	gemini_secret: secretsmanager.ISecret,
	telegram_bot_lambda: _lambda.IFunction,
) -> None:
	"""Register the stock service stack with the CDK app."""

	StocksNotificationsStack(
		app,
		"StocksNotificationsStack",
		data_bucket=data_bucket,
		gemini_secret=gemini_secret,
		telegram_bot_lambda=telegram_bot_lambda,
		env=environment,
	)