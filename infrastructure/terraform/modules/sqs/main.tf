# ── Dead-letter queue (DLQ) ───────────────────────────────────────────────────
resource "aws_sqs_queue" "dlq" {
  name                      = var.dlq_name
  message_retention_seconds = 1209600  # 14 days — keep failed messages for analysis

  tags = {
    Name = var.dlq_name
    Role = "dead-letter-queue"
  }
}

# ── Main processing queue ─────────────────────────────────────────────────────
resource "aws_sqs_queue" "main" {
  name                       = var.queue_name
  visibility_timeout_seconds = var.visibility_timeout
  message_retention_seconds  = var.message_retention_seconds

  # Reliability: redirect to DLQ after max_receive_count failed attempts
  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.dlq.arn
    maxReceiveCount     = var.max_receive_count
  })

  tags = {
    Name = var.queue_name
    Role = "main-processing-queue"
  }
}

# Allow the main queue to send to DLQ
resource "aws_sqs_queue_redrive_allow_policy" "dlq" {
  queue_url = aws_sqs_queue.dlq.id

  redrive_allow_policy = jsonencode({
    redrivePermission = "byQueue"
    sourceQueueArns   = [aws_sqs_queue.main.arn]
  })
}
