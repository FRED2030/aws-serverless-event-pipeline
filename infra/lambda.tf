# Three functions share one package: the eventflow Python package has no
# dependencies outside the Lambda runtime (boto3 is built in).

data "archive_file" "src" {
  type        = "zip"
  source_dir  = "${path.module}/../src"
  output_path = "${path.module}/build/eventflow.zip"
  excludes    = ["**/__pycache__/**"]
}

locals {
  function_names = toset(["ingest", "processor", "risk"])

  function_policies = {
    ingest    = data.aws_iam_policy_document.ingest.json
    processor = data.aws_iam_policy_document.processor.json
    risk      = data.aws_iam_policy_document.risk.json
  }

  functions = {
    ingest = {
      handler = "eventflow.ingest.handler"
      timeout = 10
      memory  = 256
      env = {
        QUEUE_URL  = aws_sqs_queue.orders.url
        TABLE_NAME = aws_dynamodb_table.orders.name
      }
    }
    processor = {
      handler = "eventflow.processor.handler"
      timeout = local.processor_timeout
      memory  = 256
      env = {
        TABLE_NAME     = aws_dynamodb_table.orders.name
        EVENT_BUS_NAME = aws_cloudwatch_event_bus.orders.name
      }
    }
    risk = {
      handler = "eventflow.risk.handler"
      timeout = 10
      memory  = 128
      env = {
        RISK_LIMIT_CENTS  = tostring(var.risk_limit_cents)
        BLOCKED_CUSTOMERS = join(",", var.blocked_customers)
      }
    }
  }
}

resource "aws_cloudwatch_log_group" "fn" {
  for_each          = local.function_names
  name              = "/aws/lambda/${local.name}-${each.key}"
  retention_in_days = var.log_retention_days
  kms_key_id        = aws_kms_key.main.arn
}

resource "aws_lambda_function" "fn" {
  #checkov:skip=CKV_AWS_117:No VPC resources are called; a VPC would add NAT cost and cold-start latency for no isolation benefit
  #checkov:skip=CKV_AWS_272:Code signing needs a Signer profile; the package is built and verified in CI instead
  #checkov:skip=CKV_AWS_116:Not invoked asynchronously (API = sync, SQS = poller with its own DLQ, Step Functions = sync with Retry/Catch)
  #checkov:skip=CKV_AWS_115:Concurrency is bounded per trigger (SQS maximum_concurrency, API throttling); reserved concurrency fails in new accounts with a 10-slot quota
  for_each = local.functions

  function_name    = "${local.name}-${each.key}"
  role             = aws_iam_role.fn[each.key].arn
  runtime          = "python3.12"
  architectures    = ["arm64"]
  handler          = each.value.handler
  filename         = data.archive_file.src.output_path
  source_code_hash = data.archive_file.src.output_base64sha256
  timeout          = each.value.timeout
  memory_size      = each.value.memory
  kms_key_arn      = aws_kms_key.main.arn

  environment {
    variables = merge({ LOG_LEVEL = "INFO" }, each.value.env)
  }

  tracing_config {
    mode = "Active"
  }

  logging_config {
    log_format = "Text" # the code already writes one JSON object per line
    log_group  = aws_cloudwatch_log_group.fn[each.key].name
  }

  depends_on = [aws_iam_role_policy.fn, aws_iam_role_policy_attachment.xray]
}

resource "aws_lambda_event_source_mapping" "processor" {
  event_source_arn                   = aws_sqs_queue.orders.arn
  function_name                      = aws_lambda_function.fn["processor"].arn
  batch_size                         = 10
  maximum_batching_window_in_seconds = 2
  function_response_types            = ["ReportBatchItemFailures"]

  scaling_config {
    maximum_concurrency = var.processor_max_concurrency
  }
}

# ---- IAM: one role per function, each with only what that function calls ----

data "aws_iam_policy_document" "lambda_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account_id]
    }
  }
}

resource "aws_iam_role" "fn" {
  for_each           = local.function_names
  name               = "${local.name}-${each.key}"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
}

resource "aws_iam_role_policy" "fn" {
  for_each = local.function_policies
  name     = "least-privilege"
  role     = aws_iam_role.fn[each.key].id
  policy   = each.value
}

resource "aws_iam_role_policy_attachment" "xray" {
  for_each   = local.function_names
  role       = aws_iam_role.fn[each.key].name
  policy_arn = "arn:${local.partition}:iam::aws:policy/AWSXRayDaemonWriteAccess"
}

data "aws_iam_policy_document" "logs_and_key" {
  for_each = local.function_names
  statement {
    sid       = "OwnLogGroup"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.fn[each.key].arn}:*"]
  }
  statement {
    sid       = "KmsForEnvTableAndQueue"
    actions   = ["kms:Decrypt", "kms:GenerateDataKey"]
    resources = [aws_kms_key.main.arn]
  }
}

data "aws_iam_policy_document" "ingest" {
  source_policy_documents = [data.aws_iam_policy_document.logs_and_key["ingest"].json]
  statement {
    sid       = "QueueOrders"
    actions   = ["sqs:SendMessage"]
    resources = [aws_sqs_queue.orders.arn]
  }
  statement {
    sid       = "ReadOrderStatus"
    actions   = ["dynamodb:GetItem"]
    resources = [aws_dynamodb_table.orders.arn]
  }
}

data "aws_iam_policy_document" "processor" {
  source_policy_documents = [data.aws_iam_policy_document.logs_and_key["processor"].json]
  statement {
    sid       = "ConsumeOrders"
    actions   = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes"]
    resources = [aws_sqs_queue.orders.arn]
  }
  statement {
    sid       = "WriteOrders"
    actions   = ["dynamodb:PutItem", "dynamodb:GetItem", "dynamodb:UpdateItem"]
    resources = [aws_dynamodb_table.orders.arn]
  }
  statement {
    sid       = "PublishOrderEvents"
    actions   = ["events:PutEvents"]
    resources = [aws_cloudwatch_event_bus.orders.arn]
  }
}

data "aws_iam_policy_document" "risk" {
  source_policy_documents = [data.aws_iam_policy_document.logs_and_key["risk"].json]
}
