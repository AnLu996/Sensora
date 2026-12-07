"""Pruebas de las alertas SNS, el archivo en S3 y el autorizador de la API."""
from __future__ import annotations

import json
from typing import Any

import boto3
import pytest

from cloud.tests.helpers import load_lambda_module

process_mod = load_lambda_module("process_handler")


def _record(event_id: str, event_type: str = "anomaly_detected") -> dict[str, str]:
    return {"messageId": event_id, "body": json.dumps({
        "event_id": event_id, "event_type": event_type, "building_id": "A", "room_id": "A101",
        "rule_name": "co2_high", "metric": "co2", "value": 1800.0, "threshold": 1000.0,
    })}


def test_new_events_are_archived_and_alerts_respect_cooldown(
    aws_mock_env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    sns = boto3.client("sns", region_name="us-east-1")
    topic = sns.create_topic(Name="alerts")["TopicArn"]
    queue_url = aws_mock_env["sqs"].create_queue(QueueName="inbox")["QueueUrl"]
    queue_arn = aws_mock_env["sqs"].get_queue_attributes(
        QueueUrl=queue_url, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
    sns.subscribe(TopicArn=topic, Protocol="sqs", Endpoint=queue_arn)
    s3 = boto3.client("s3", region_name="us-east-1")
    s3.create_bucket(Bucket="archive-test")
    monkeypatch.setenv("SNS_TOPIC_ARN", topic)
    monkeypatch.setenv("ARCHIVE_BUCKET", "archive-test")
    process_mod.reset_service_cache()

    batch = {"Records": [_record("e1"), _record("e2"), _record("e3", "sensor_aggregate")]}
    assert process_mod.lambda_handler(batch, None) == {"batchItemFailures": []}
    assert process_mod.lambda_handler(batch, None) == {"batchItemFailures": []}  # duplicados

    alerts = aws_mock_env["sqs"].receive_message(QueueUrl=queue_url, MaxNumberOfMessages=10)
    assert len(alerts["Messages"]) == 1  # misma aula y regla: un solo aviso
    objects = s3.list_objects_v2(Bucket="archive-test")["Contents"]
    assert len(objects) == 1  # los duplicados no se archivan otra vez
    body = s3.get_object(Bucket="archive-test", Key=objects[0]["Key"])["Body"].read().decode()
    assert [json.loads(line)["event_id"] for line in body.splitlines()] == ["e1", "e2", "e3"]


def test_failing_alert_does_not_retry_persisted_events(
    aws_mock_env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SNS_TOPIC_ARN", "arn:aws:sns:us-east-1:123456789012:missing")
    process_mod.reset_service_cache()

    assert process_mod.lambda_handler({"Records": [_record("e9")]}, None) == {"batchItemFailures": []}
    assert aws_mock_env["table"].get_item(Key={"event_id": "e9"})["Item"]["rule_name"] == "co2_high"


@pytest.mark.parametrize(("headers", "allowed"), [
    ({"x-api-key": "secreta"}, True), ({"x-api-key": "otra"}, False), ({}, False),
])
def test_authorizer(headers: dict[str, str], allowed: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("API_KEY", "secreta")
    authorizer = load_lambda_module("authorizer")
    assert authorizer.lambda_handler({"headers": headers}, None) == {"isAuthorized": allowed}
