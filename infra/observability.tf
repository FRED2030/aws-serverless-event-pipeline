# Alarms for the failure modes that matter in an async pipeline: messages
# piling up or dead-lettering, function errors, API 5xx, and failed workflows.
# Every alarm links to a runbook.

locals {
  runbooks = "https://github.com/FRED2030/aws-serverless-event-pipeline/blob/main/docs/runbooks"
}

resource "aws_sns_topic" "alarms" {
  name              = "${local.name}-alarms"
  kms_master_key_id = aws_kms_key.main.arn
}

resource "aws_sns_topic_subscription" "email" {
  count     = var.alarm_email == "" ? 0 : 1
  topic_arn = aws_sns_topic.alarms.arn
  protocol  = "email"
  endpoint  = var.alarm_email
}

locals {
  alarms = {
    orders-dlq-not-empty = {
      description = "Orders failed processing ${local.max_receive_count} times and are in the DLQ. Runbook: ${local.runbooks}/dlq-not-empty.md"
      namespace   = "AWS/SQS"
      metric      = "ApproximateNumberOfMessagesVisible"
      dimensions  = { QueueName = aws_sqs_queue.orders_dlq.name }
      statistic   = "Maximum"
      threshold   = 0
    }
    events-dlq-not-empty = {
      description = "EventBridge could not start the workflow for some orders. Runbook: ${local.runbooks}/dlq-not-empty.md"
      namespace   = "AWS/SQS"
      metric      = "ApproximateNumberOfMessagesVisible"
      dimensions  = { QueueName = aws_sqs_queue.events_dlq.name }
      statistic   = "Maximum"
      threshold   = 0
    }
    orders-backlog-age = {
      description = "The oldest queued order is over 5 minutes old: processing is stuck or too slow. Runbook: ${local.runbooks}/backlog.md"
      namespace   = "AWS/SQS"
      metric      = "ApproximateAgeOfOldestMessage"
      dimensions  = { QueueName = aws_sqs_queue.orders.name }
      statistic   = "Maximum"
      threshold   = 300
    }
    api-5xx = {
      description = "The order API returned 5xx errors. Runbook: ${local.runbooks}/api-errors.md"
      namespace   = "AWS/ApiGateway"
      metric      = "5xx"
      dimensions  = { ApiId = aws_apigatewayv2_api.http.id, Stage = "$default" }
      statistic   = "Sum"
      threshold   = 5
    }
    workflow-failed = {
      description = "Order workflows failed after retries; those orders are marked FAILED. Runbook: ${local.runbooks}/workflow-failures.md"
      namespace   = "AWS/States"
      metric      = "ExecutionsFailed"
      dimensions  = { StateMachineArn = aws_sfn_state_machine.order.arn }
      statistic   = "Sum"
      threshold   = 0
    }
  }

  function_alarms = {
    for name, fn in aws_lambda_function.fn : "${name}-errors" => {
      description = "The ${name} function is throwing errors. Runbook: ${local.runbooks}/function-errors.md"
      namespace   = "AWS/Lambda"
      metric      = "Errors"
      dimensions  = { FunctionName = fn.function_name }
      statistic   = "Sum"
      threshold   = 0
    }
  }
}

resource "aws_cloudwatch_metric_alarm" "this" {
  for_each = merge(local.alarms, local.function_alarms)

  alarm_name          = "${local.name}-${each.key}"
  alarm_description   = each.value.description
  namespace           = each.value.namespace
  metric_name         = each.value.metric
  dimensions          = each.value.dimensions
  statistic           = each.value.statistic
  period              = 60
  evaluation_periods  = 5
  datapoints_to_alarm = 2
  threshold           = each.value.threshold
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alarms.arn]
  ok_actions          = [aws_sns_topic.alarms.arn]
}

resource "aws_cloudwatch_dashboard" "main" {
  dashboard_name = local.name
  dashboard_body = jsonencode({
    widgets = [
      {
        type = "metric", x = 0, y = 0, width = 12, height = 6
        properties = {
          title  = "API: requests, 4xx, 5xx"
          region = local.region
          stat   = "Sum"
          period = 60
          metrics = [
            ["AWS/ApiGateway", "Count", "ApiId", aws_apigatewayv2_api.http.id, "Stage", "$default"],
            [".", "4xx", ".", ".", ".", "."],
            [".", "5xx", ".", ".", ".", "."],
          ]
        }
      },
      {
        type = "metric", x = 12, y = 0, width = 12, height = 6
        properties = {
          title  = "API latency (p50 / p99, ms)"
          region = local.region
          period = 60
          metrics = [
            ["AWS/ApiGateway", "Latency", "ApiId", aws_apigatewayv2_api.http.id, "Stage", "$default", { stat = "p50" }],
            ["...", { stat = "p99" }],
          ]
        }
      },
      {
        type = "metric", x = 0, y = 6, width = 12, height = 6
        properties = {
          title  = "Queue: backlog, oldest message age (s), DLQ"
          region = local.region
          stat   = "Maximum"
          period = 60
          metrics = [
            ["AWS/SQS", "ApproximateNumberOfMessagesVisible", "QueueName", aws_sqs_queue.orders.name],
            [".", "ApproximateAgeOfOldestMessage", ".", ".", { yAxis = "right" }],
            [".", "ApproximateNumberOfMessagesVisible", ".", aws_sqs_queue.orders_dlq.name],
          ]
        }
      },
      {
        type = "metric", x = 12, y = 6, width = 12, height = 6
        properties = {
          title   = "Workflow: started, succeeded, failed"
          region  = local.region
          stat    = "Sum"
          period  = 60
          metrics = [for m in ["ExecutionsStarted", "ExecutionsSucceeded", "ExecutionsFailed"] : ["AWS/States", m, "StateMachineArn", aws_sfn_state_machine.order.arn]]
        }
      },
      {
        type = "metric", x = 0, y = 12, width = 12, height = 6
        properties = {
          title   = "Function errors"
          region  = local.region
          stat    = "Sum"
          period  = 60
          metrics = [for fn in aws_lambda_function.fn : ["AWS/Lambda", "Errors", "FunctionName", fn.function_name]]
        }
      },
      {
        type = "metric", x = 12, y = 12, width = 12, height = 6
        properties = {
          title   = "Function duration p99 (ms)"
          region  = local.region
          stat    = "p99"
          period  = 60
          metrics = [for fn in aws_lambda_function.fn : ["AWS/Lambda", "Duration", "FunctionName", fn.function_name]]
        }
      },
    ]
  })
}
