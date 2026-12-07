"""Crea (o actualiza) el panel y las alarmas de CampusPulse en CloudWatch.

Uso: AWS_PROFILE=<perfil> python infrastructure/cloudwatch/setup_monitoring.py
"""
import json

import boto3

REGION = "us-east-1"
FUNCTIONS = [f"campuspulse-{n}-academy" for n in ("ingest", "process", "query", "cloud-rules", "predict")]
QUEUE, DLQ, TABLE = "campuspulse-events", "campuspulse-events-dlq", "campuspulse-events"

cw = boto3.client("cloudwatch", region_name=REGION)
api_id = next(a["ApiId"] for a in boto3.client("apigatewayv2", region_name=REGION).get_apis()["Items"]
              if a["Name"] == "campuspulse-api-academy")


def widget(x, y, title, metrics, stat="Sum"):
    return {"type": "metric", "x": x, "y": y, "width": 12, "height": 6,
            "properties": {"title": title, "region": REGION, "stat": stat, "period": 60,
                           "view": "timeSeries", "metrics": metrics}}


def per_function(name):
    return [["AWS/Lambda", name, "FunctionName", f] for f in FUNCTIONS]


body = {"widgets": [
    widget(0, 0, "Lambda: invocaciones", per_function("Invocations")),
    widget(12, 0, "Lambda: errores", per_function("Errors")),
    widget(0, 6, "Lambda: duración p95 (ms)", per_function("Duration"), "p95"),
    widget(12, 6, "Lambda: ejecuciones concurrentes", per_function("ConcurrentExecutions"), "Maximum"),
    widget(0, 12, "API Gateway: peticiones y errores",
           [["AWS/ApiGateway", m, "ApiId", api_id] for m in ("Count", "4xx", "5xx")]),
    widget(12, 12, "API Gateway: latencia p95 (ms)", [["AWS/ApiGateway", "Latency", "ApiId", api_id]], "p95"),
    widget(0, 18, "SQS: mensajes en cola y en DLQ",
           [["AWS/SQS", "ApproximateNumberOfMessagesVisible", "QueueName", q] for q in (QUEUE, DLQ)], "Maximum"),
    widget(12, 18, "DynamoDB: capacidad consumida",
           [["AWS/DynamoDB", m, "TableName", TABLE]
            for m in ("ConsumedWriteCapacityUnits", "ConsumedReadCapacityUnits")]),
]}
cw.put_dashboard(DashboardName="CampusPulse", DashboardBody=json.dumps(body))


def alarm(name, namespace, metric, dimensions, threshold, stat="Sum", periods=1):
    cw.put_metric_alarm(
        AlarmName=name, Namespace=namespace, MetricName=metric,
        Dimensions=[{"Name": k, "Value": v} for k, v in dimensions.items()],
        Statistic=stat, Period=60, EvaluationPeriods=periods, Threshold=threshold,
        ComparisonOperator="GreaterThanThreshold", TreatMissingData="notBreaching")


alarm("campuspulse-process-errors", "AWS/Lambda", "Errors", {"FunctionName": FUNCTIONS[1]}, 0)
alarm("campuspulse-dlq-messages", "AWS/SQS", "ApproximateNumberOfMessagesVisible", {"QueueName": DLQ}, 0, "Maximum")
alarm("campuspulse-queue-stuck", "AWS/SQS", "ApproximateAgeOfOldestMessage", {"QueueName": QUEUE}, 120, "Maximum", 2)
print("Panel 'CampusPulse' y 3 alarmas listos")
