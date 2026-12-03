locals {
  use_lab_role = var.lab_role_arn != ""
}

# ── Local role (LocalStack only) ──────────────────────────────────────────────
resource "aws_iam_role" "lambda_local" {
  count = local.use_lab_role ? 0 : 1
  name  = "${var.project}-lambda-role-${var.environment}"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Action    = "sts:AssumeRole"
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
    }]
  })
}

# ── Políticas IAM (solo LocalStack — LabRole ya las tiene incluidas) ──────────
resource "aws_iam_policy" "dynamodb" {
  count       = local.use_lab_role ? 0 : 1
  name        = "${var.project}-dynamodb-${var.environment}"
  description = "Allow Lambda to read/write CampusPulse events table"

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow"
      Action = [
        "dynamodb:PutItem",
        "dynamodb:GetItem",
        "dynamodb:Query",
        "dynamodb:Scan",
        "dynamodb:UpdateItem",
        "dynamodb:ConditionCheckItem"
      ]
      Resource = [
        var.dynamodb_table_arn,
        "${var.dynamodb_table_arn}/index/*"
      ]
    }]
  })
}

resource "aws_iam_policy" "sqs" {
  count       = local.use_lab_role ? 0 : 1
  name        = "${var.project}-sqs-${var.environment}"
  description = "Allow Lambda to send/receive SQS messages"

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow"
      Action = [
        "sqs:SendMessage",
        "sqs:ReceiveMessage",
        "sqs:DeleteMessage",
        "sqs:GetQueueAttributes",
        "sqs:ChangeMessageVisibility"
      ]
      Resource = [var.sqs_queue_arn, var.sqs_dlq_arn]
    }]
  })
}

resource "aws_iam_policy" "logs" {
  count       = local.use_lab_role ? 0 : 1
  name        = "${var.project}-logs-${var.environment}"
  description = "Allow Lambda to write CloudWatch logs"

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow"
      Action = [
        "logs:CreateLogGroup",
        "logs:CreateLogStream",
        "logs:PutLogEvents"
      ]
      Resource = "arn:aws:logs:*:*:*"
    }]
  })
}

# ── Attach policies to local role (LocalStack only) ───────────────────────────
resource "aws_iam_role_policy_attachment" "dynamodb" {
  count      = local.use_lab_role ? 0 : 1
  role       = aws_iam_role.lambda_local[0].name
  policy_arn = aws_iam_policy.dynamodb[0].arn
}

resource "aws_iam_role_policy_attachment" "sqs" {
  count      = local.use_lab_role ? 0 : 1
  role       = aws_iam_role.lambda_local[0].name
  policy_arn = aws_iam_policy.sqs[0].arn
}

resource "aws_iam_role_policy_attachment" "logs" {
  count      = local.use_lab_role ? 0 : 1
  role       = aws_iam_role.lambda_local[0].name
  policy_arn = aws_iam_policy.logs[0].arn
}
