"""Fixtures compartidas para pruebas unitarias aisladas de Cloud Functions con `moto`.

Configura credenciales AWS ficticias y crea en memoria (sin red ni AWS real) la
tabla DynamoDB `campuspulse-events` con sus 2 índices GSI y la cola SQS
`campuspulse-events` idénticas al esquema desplegado por Terraform.
"""
from __future__ import annotations

from typing import Any

import boto3
import pytest
from moto import mock_aws

from cloud.tests.helpers import load_lambda_module

TABLE_NAME = "campuspulse-events"
QUEUE_NAME = "campuspulse-events"
REGION_NAME = "us-east-1"


@pytest.fixture(autouse=True)
def fake_aws_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    """Garantiza aislamiento total: ningún test puede usar credenciales reales de AWS."""
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_SECURITY_TOKEN", "testing")
    monkeypatch.setenv("AWS_SESSION_TOKEN", "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", REGION_NAME)
    monkeypatch.setenv("AWS_REGION_NAME", REGION_NAME)
    monkeypatch.setenv("DYNAMODB_TABLE", TABLE_NAME)
    monkeypatch.delenv("AWS_PROFILE", raising=False)


@pytest.fixture()
def aws_mock_env(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Levanta DynamoDB (con 2 GSIs) y SQS en memoria usando `moto.mock_aws()`."""
    with mock_aws():
        sqs = boto3.client("sqs", region_name=REGION_NAME)
        queue_url = sqs.create_queue(QueueName=QUEUE_NAME)["QueueUrl"]
        monkeypatch.setenv("SQS_QUEUE_URL", queue_url)

        dynamodb = boto3.resource("dynamodb", region_name=REGION_NAME)
        table = dynamodb.create_table(
            TableName=TABLE_NAME,
            KeySchema=[{"AttributeName": "event_id", "KeyType": "HASH"}],
            AttributeDefinitions=[
                {"AttributeName": "event_id", "AttributeType": "S"},
                {"AttributeName": "building_id", "AttributeType": "S"},
                {"AttributeName": "timestamp", "AttributeType": "S"},
                {"AttributeName": "event_type", "AttributeType": "S"},
            ],
            GlobalSecondaryIndexes=[
                {
                    "IndexName": "building_id-timestamp-index",
                    "KeySchema": [
                        {"AttributeName": "building_id", "KeyType": "HASH"},
                        {"AttributeName": "timestamp", "KeyType": "RANGE"},
                    ],
                    "Projection": {"ProjectionType": "ALL"},
                },
                {
                    "IndexName": "event_type-timestamp-index",
                    "KeySchema": [
                        {"AttributeName": "event_type", "KeyType": "HASH"},
                        {"AttributeName": "timestamp", "KeyType": "RANGE"},
                    ],
                    "Projection": {"ProjectionType": "ALL"},
                },
            ],
            BillingMode="PAY_PER_REQUEST",
        )
        table.wait_until_exists()

        # Reinicia cachés internos de los handlers antes y después de cada test
        for folder in (
            "ingest_handler",
            "process_handler",
            "query_handler",
            "cloud_rules_handler",
            "predict_handler",
        ):
            mod = load_lambda_module(folder)
            if hasattr(mod, "reset_service_cache"):
                mod.reset_service_cache()

        yield {
            "sqs": sqs,
            "queue_url": queue_url,
            "dynamodb": dynamodb,
            "table": table,
        }

        for folder in (
            "ingest_handler",
            "process_handler",
            "query_handler",
            "cloud_rules_handler",
            "predict_handler",
        ):
            mod = load_lambda_module(folder)
            if hasattr(mod, "reset_service_cache"):
                mod.reset_service_cache()
