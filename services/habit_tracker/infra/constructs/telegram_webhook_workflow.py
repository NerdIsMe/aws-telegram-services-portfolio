from __future__ import annotations

from pathlib import Path

from aws_cdk import Duration, triggers
from aws_cdk import aws_apigatewayv2 as apigatewayv2
from aws_cdk import aws_apigatewayv2_integrations as apigatewayv2_integrations
from aws_cdk import aws_lambda as _lambda
from aws_cdk import aws_secretsmanager as secretsmanager
from aws_cdk import aws_stepfunctions as sfn
from aws_cdk import aws_stepfunctions_tasks as tasks
from aws_cdk.aws_lambda_python_alpha import PythonFunction
from constructs import Construct


class TelegramWebhookWorkflow(Construct):
    """Own the Telegram webhook workflow and its HTTP API entrypoint."""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        agent_function: _lambda.IFunction,
        verifier_function: _lambda.IFunction,
        telegram_sender_function: _lambda.IFunction,
        telegram_webhook_secret: str,
        telegram_bots_secret: secretsmanager.ISecret,
        lambda_root: Path,
        telegram_bot_name: str,
    ) -> None:
        """Create the Telegram webhook workflow resources.

        Args:
            scope: The construct scope.
            construct_id: The construct identifier.
            agent_function: The callback-based habit tracker agent Lambda.
            verifier_function: The Telegram verification Lambda.
            telegram_sender_function: The shared Telegram invoke Lambda.
            telegram_webhook_secret: The secret path segment for the webhook route.
            telegram_bots_secret: Shared Telegram bots secret (for bot token lookup).
            lambda_root: Root directory containing service Lambda packages.
            telegram_bot_name: Key in the bots secret that holds this bot's token.
        """

        super().__init__(scope, construct_id)

        verify_request = tasks.LambdaInvoke(
            self,
            "VerifyTelegramRequest",
            lambda_function=verifier_function,
            payload=sfn.TaskInput.from_json_path_at("$"),
            result_path="$.verification",
        )

        invoke_habit_tracker = tasks.LambdaInvoke(
            self,
            "InvokeHabitTrackerAgent",
            lambda_function=agent_function,
            integration_pattern=sfn.IntegrationPattern.WAIT_FOR_TASK_TOKEN,
            payload=sfn.TaskInput.from_object(
                {
                    "message": sfn.JsonPath.string_at("$.verification.Payload.message.text"),
                    "thread_id": sfn.JsonPath.string_at(
                        "$.verification.Payload.telegram_chat_id"
                    ),
                    "bot_name": sfn.JsonPath.string_at("$.verification.Payload.bot_name"),
                    "telegram_user_id": sfn.JsonPath.string_at(
                        "$.verification.Payload.telegram_user_id"
                    ),
                    "telegram_chat_id": sfn.JsonPath.string_at(
                        "$.verification.Payload.telegram_chat_id"
                    ),
                    "task_token": sfn.JsonPath.task_token,
                    "mode": "direct_reply",
                }
            ),
            result_path="$.agent",
        )

        send_reply = tasks.LambdaInvoke(
            self,
            "SendTelegramReply",
            lambda_function=telegram_sender_function,
            payload=sfn.TaskInput.from_object(
                {
                    "bot_name": sfn.JsonPath.string_at("$.agent.delivery.bot_name"),
                    "action": sfn.JsonPath.string_at("$.agent.delivery.action"),
                    "telegram_user_id": sfn.JsonPath.string_at(
                        "$.agent.delivery.telegram_user_id"
                    ),
                    "telegram_chat_id": sfn.JsonPath.string_at(
                        "$.agent.delivery.telegram_chat_id"
                    ),
                    "message_text": sfn.JsonPath.string_at("$.agent.delivery.message_text"),
                }
            ),
            result_path="$.delivery",
        )

        self.state_machine = sfn.StateMachine(
            self,
            "TelegramWorkflowStateMachine",
            definition_body=sfn.DefinitionBody.from_chainable(
                verify_request.next(invoke_habit_tracker).next(send_reply)
            ),
            timeout=Duration.minutes(3),
        )

        self.http_api = apigatewayv2.HttpApi(
            self,
            "TelegramHttpApi",
            create_default_stage=False,
        )
        self.http_api.add_routes(
            path=f"/habit-tracker-webhook/{telegram_webhook_secret}",
            methods=[apigatewayv2.HttpMethod.POST],
            integration=apigatewayv2_integrations.HttpStepFunctionsIntegration(
                "StartTelegramWorkflowExecution",
                state_machine=self.state_machine,
                subtype=apigatewayv2.HttpIntegrationSubtype.STEPFUNCTIONS_START_EXECUTION,
                parameter_mapping=apigatewayv2.ParameterMapping()
                .custom("StateMachineArn", self.state_machine.state_machine_arn)
                .custom("Input", "$request.body")
                .custom("Name", "$context.requestId"),
            ),
        )
        http_stage = apigatewayv2.HttpStage(
            self,
            "TelegramHttpApiStage",
            http_api=self.http_api,
            stage_name="$default",
            auto_deploy=True,
            throttle=apigatewayv2.ThrottleSettings(burst_limit=5, rate_limit=3),
        )

        set_webhook_fn = PythonFunction(
            self,
            "SetTelegramWebhookFunction",
            runtime=_lambda.Runtime.PYTHON_3_13,
            entry=str(lambda_root / "set-telegram-webhook"),
            index="lambda_function.py",
            handler="lambda_handler",
            timeout=Duration.seconds(30),
            memory_size=128,
            environment={
                "WEBHOOK_URL": f"{self.http_api.api_endpoint}/habit-tracker-webhook/{telegram_webhook_secret}",
                "TELEGRAM_BOTS_SECRET_NAME": telegram_bots_secret.secret_name,
                "TELEGRAM_BOT_KEY": telegram_bot_name,
            },
        )
        telegram_bots_secret.grant_read(set_webhook_fn)

        triggers.Trigger(
            self,
            "SetTelegramWebhookTrigger",
            handler=set_webhook_fn,
            execute_after=[http_stage],
            invocation_type=triggers.InvocationType.REQUEST_RESPONSE,
        )
