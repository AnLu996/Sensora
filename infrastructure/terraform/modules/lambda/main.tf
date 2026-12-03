locals {
  full_name   = "${var.project}-${var.function_name}-${var.environment}"
  builds_path = "${path.module}/builds"
  zip_path    = "${local.builds_path}/${var.function_name}.zip"
}

# Package the Lambda source directory into a zip
data "archive_file" "zip" {
  type        = "zip"
  source_dir  = var.source_dir
  output_path = local.zip_path
  excludes    = ["__pycache__", "*.pyc", "tests", ".pytest_cache"]
}

# CloudWatch log group (created before the function so retention is applied immediately)
resource "aws_cloudwatch_log_group" "this" {
  name              = "/aws/lambda/${local.full_name}"
  retention_in_days = var.log_retention_days

  tags = {
    Function = local.full_name
  }
}

# Lambda function
resource "aws_lambda_function" "this" {
  function_name    = local.full_name
  filename         = data.archive_file.zip.output_path
  source_code_hash = data.archive_file.zip.output_base64sha256
  role             = var.role_arn
  handler          = var.handler
  runtime          = var.runtime
  timeout          = var.timeout
  memory_size      = var.memory_size

  dynamic "vpc_config" {
    for_each = var.enable_vpc ? [1] : []
    content {
      subnet_ids         = var.vpc_subnet_ids
      security_group_ids = var.vpc_security_group_ids
    }
  }

  environment {
    variables = var.environment_variables
  }

  depends_on = [aws_cloudwatch_log_group.this]

  tags = {
    Function = var.function_name
  }
}

# SQS event source mapping (optional — only for process_handler)
resource "aws_lambda_event_source_mapping" "sqs" {
  count = var.enable_sqs_trigger ? 1 : 0

  event_source_arn                   = var.sqs_trigger_arn
  function_name                      = aws_lambda_function.this.arn
  batch_size                         = var.sqs_batch_size
  maximum_batching_window_in_seconds = 5

  # Reliability: report individual item failures instead of failing the whole batch
  function_response_types = ["ReportBatchItemFailures"]
}
