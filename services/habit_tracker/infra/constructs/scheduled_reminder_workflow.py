from __future__ import annotations

from aws_cdk import Duration
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as _lambda
from aws_cdk import aws_scheduler as scheduler
from aws_cdk import aws_stepfunctions as sfn
from aws_cdk import aws_stepfunctions_tasks as tasks
from constructs import Construct


DAILY_STARTER_SCHEDULE_ID = "DailyStarterSchedule"


class ScheduledReminderWorkflow(Construct):
    """Own the scheduled reminder workflow and EventBridge schedule."""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        agent_function: _lambda.IFunction,
        reminder_function: _lambda.IFunction,
        reminder_reschedule_function: _lambda.Function,
        telegram_sender_function: _lambda.IFunction,
        default_timezone: str,
        starter_hour: str,
        starter_minute: str,
        starter_flexible_window_minutes: int,
    ) -> None:
        """Create the scheduled reminder workflow resources.

        Args:
            scope: The construct scope.
            construct_id: The construct identifier.
            agent_function: The callback-based habit tracker agent Lambda.
            reminder_function: The reminder preparation Lambda.
            reminder_reschedule_function: The scheduler follow-up Lambda.
            telegram_sender_function: The shared Telegram invoke Lambda.
            default_timezone: The timezone for cron evaluation.
            starter_hour: Daily schedule hour.
            starter_minute: Daily schedule minute.
            starter_flexible_window_minutes: Scheduler flexibility window.
        """

        super().__init__(scope, construct_id)

        prepare_scheduled_reminder = tasks.LambdaInvoke(
            self,
            "PrepareScheduledReminder",
            lambda_function=reminder_function,
            payload=sfn.TaskInput.from_json_path_at("$"),
            result_path="$.reminder",
        )

        invoke_scheduled_reminder = tasks.LambdaInvoke(
            self,
            "InvokeScheduledReminderAgent",
            lambda_function=agent_function,
            integration_pattern=sfn.IntegrationPattern.WAIT_FOR_TASK_TOKEN,
            payload=sfn.TaskInput.from_object(
                {
                    "message": sfn.JsonPath.string_at(
                        "$.reminder.Payload.agent_request.message"
                    ),
                    "thread_id": sfn.JsonPath.string_at(
                        "$.reminder.Payload.agent_request.thread_id"
                    ),
                    "bot_name": sfn.JsonPath.string_at("$.reminder.Payload.bot_name"),
                    "telegram_user_id": sfn.JsonPath.string_at(
                        "$.reminder.Payload.telegram_user_id"
                    ),
                    "telegram_chat_id": sfn.JsonPath.string_at(
                        "$.reminder.Payload.telegram_chat_id"
                    ),
                    "task_token": sfn.JsonPath.task_token,
                    "mode": "scheduled_reminder",
                }
            ),
            result_path="$.agent",
        )

        send_scheduled_reminder = tasks.LambdaInvoke(
            self,
            "SendScheduledReminder",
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
                    "message_text": sfn.JsonPath.string_at(
                        "$.agent.delivery.message_text"
                    ),
                }
            ),
            result_path="$.delivery",
        )

        schedule_next_scheduled_reminder = tasks.LambdaInvoke(
            self,
            "ScheduleNextScheduledReminder",
            lambda_function=reminder_reschedule_function,
            payload=sfn.TaskInput.from_object(
                {
                    "invoked_at": sfn.JsonPath.string_at("$$.Execution.StartTime"),
                    "execution_id": sfn.JsonPath.string_at("$$.Execution.Id"),
                    "state_machine_arn": sfn.JsonPath.string_at("$$.StateMachine.Id"),
                    "scheduler_role_arn": sfn.JsonPath.string_at(
                        "$.scheduler.scheduler_role_arn"
                    ),
                }
            ),
            result_path="$.reschedule",
        )

        reminder_scheduler_role = iam.Role(
            self,
            "ScheduledReminderSchedulerRole",
            assumed_by=iam.ServicePrincipal("scheduler.amazonaws.com"),
        )
        skip_scheduled_reminder = sfn.Pass(self, "SkipScheduledReminder")
        should_send_scheduled_reminder = sfn.Choice(
            self,
            "ShouldSendScheduledReminder",
        )
        should_send_scheduled_reminder.when(
            sfn.Condition.string_equals("$.agent.status", "skipped"),
            skip_scheduled_reminder.next(schedule_next_scheduled_reminder),
        )
        should_send_scheduled_reminder.otherwise(
            send_scheduled_reminder.next(schedule_next_scheduled_reminder)
        )

        self.state_machine = sfn.StateMachine(
            self,
            "ReminderWorkflowStateMachine",
            definition_body=sfn.DefinitionBody.from_chainable(
                sfn.Pass(
                    self,
                    "AttachReminderSchedulerRoleArn",
                    parameters={
                        "scheduler_role_arn": reminder_scheduler_role.role_arn,
                    },
                    result_path="$.scheduler",
                )
                .next(prepare_scheduled_reminder)
                .next(invoke_scheduled_reminder)
                .next(should_send_scheduled_reminder)
            ),
            timeout=Duration.minutes(3),
        )

        reminder_scheduler_role.add_to_policy(
            iam.PolicyStatement(
                actions=["states:StartExecution"],
                resources=[self.state_machine.state_machine_arn],
            )
        )

        scheduler.CfnSchedule(
            self,
            DAILY_STARTER_SCHEDULE_ID,
            description=f"Scheduled habit reminder at {starter_hour}:{starter_minute}",
            schedule_expression=f"cron({starter_minute} {starter_hour} * * ? *)",
            schedule_expression_timezone=default_timezone,
            flexible_time_window=scheduler.CfnSchedule.FlexibleTimeWindowProperty(
                mode="FLEXIBLE",
                maximum_window_in_minutes=starter_flexible_window_minutes,
            ),
            target=scheduler.CfnSchedule.TargetProperty(
                arn=self.state_machine.state_machine_arn,
                role_arn=reminder_scheduler_role.role_arn,
                input="{}",
            ),
        )