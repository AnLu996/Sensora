output "alarm_names" {
  description = "Lista de nombres de alarmas CloudWatch creadas"
  value = concat(
    [
      aws_cloudwatch_metric_alarm.dlq_depth.alarm_name,
      aws_cloudwatch_metric_alarm.ingest_p99_latency.alarm_name,
    ],
    [for alarm in aws_cloudwatch_metric_alarm.lambda_errors : alarm.alarm_name],
  )
}
