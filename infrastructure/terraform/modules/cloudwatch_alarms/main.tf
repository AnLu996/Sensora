locals {
  prefix = "${var.project}-${var.environment}"
}

# ── Alarma 1: Profundidad de la DLQ (mensajes fallidos tras 3 intentos) ───────
resource "aws_cloudwatch_metric_alarm" "dlq_depth" {
  alarm_name          = "${local.prefix}-dlq-depth"
  alarm_description   = "Dispara alerta cuando hay mensajes visibles en la SQS DLQ de CampusPulse"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  metric_name         = "ApproximateNumberOfMessagesVisible"
  namespace           = "AWS/SQS"
  period              = 60
  statistic           = "Maximum"
  threshold           = 0
  treat_missing_data  = "notBreaching"
  alarm_actions       = var.alarm_actions

  dimensions = {
    QueueName = var.dlq_name
  }

  tags = {
    Name = "${local.prefix}-dlq-depth"
  }
}

# ── Alarmas 2..6: Errores por cada función Lambda ─────────────────────────────
resource "aws_cloudwatch_metric_alarm" "lambda_errors" {
  for_each = var.lambda_function_names

  alarm_name          = "${local.prefix}-lambda-errors-${each.key}"
  alarm_description   = "Dispara alerta si la Lambda ${each.value} registra errores de ejecución"
  comparison_operator = "GreaterThanOrEqualToThreshold"
  evaluation_periods  = 1
  metric_name         = "Errors"
  namespace           = "AWS/Lambda"
  period              = 60
  statistic           = "Sum"
  threshold           = 1
  treat_missing_data  = "notBreaching"
  alarm_actions       = var.alarm_actions

  dimensions = {
    FunctionName = each.value
  }

  tags = {
    Name     = "${local.prefix}-lambda-errors-${each.key}"
    Function = each.key
  }
}

# ── Alarma 7: Latencia p99 en Lambda de ingesta ───────────────────────────────
resource "aws_cloudwatch_metric_alarm" "ingest_p99_latency" {
  alarm_name          = "${local.prefix}-ingest-p99-latency"
  alarm_description   = "Dispara alerta si la latencia p99 de ingest_handler supera ${var.p99_latency_threshold_ms} ms"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  metric_name         = "Duration"
  namespace           = "AWS/Lambda"
  period              = 60
  extended_statistic  = "p99"
  threshold           = var.p99_latency_threshold_ms
  treat_missing_data  = "notBreaching"
  alarm_actions       = var.alarm_actions

  dimensions = {
    FunctionName = var.lambda_function_names["ingest"]
  }

  tags = {
    Name = "${local.prefix}-ingest-p99-latency"
  }
}
