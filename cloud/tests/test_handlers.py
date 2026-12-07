import importlib.util
import json
from decimal import Decimal
from pathlib import Path

FUNCTIONS = Path(__file__).resolve().parent.parent / "functions"


def load(name):
    spec = importlib.util.spec_from_file_location(name, FUNCTIONS / name / "handler.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


EVENT = {"event_id": "e1", "event_type": "sensor_reading", "building_id": "A", "room_id": "A101",
         "sensor_id": "A101-co2", "metric": "co2", "value": 612.5, "unit": "ppm", "fog_id": "fog-a"}


class FakeSqs:
    def __init__(self):
        self.sent = []

    def send_message(self, **params):
        self.sent.append(params)
        return {"MessageId": "m1"}


def test_ingest_queues_valid_events_without_fifo_parameters():
    handler, sqs = load("ingest_handler"), FakeSqs()
    service = handler.IngestService(handler.SqsEventPublisher(sqs, "https://sqs/queue"))
    assert handler.lambda_handler({"body": json.dumps(EVENT)}, None, service)["statusCode"] == 202
    assert "MessageGroupId" not in sqs.sent[0]
    assert handler.lambda_handler({"body": '{"event_id": "x"}'}, None, service)["statusCode"] == 400


def test_process_stores_decimals_and_reports_only_bad_records():
    handler = load("process_handler")

    class Repo:
        items = []

        def save_idempotent(self, item):
            self.items.append(item)

    records = [{"messageId": "ok", "body": json.dumps(EVENT)}, {"messageId": "bad", "body": "no-json"}]
    result = handler.lambda_handler({"Records": records}, None, handler.ProcessBatchService(Repo()))
    assert result == {"batchItemFailures": [{"itemIdentifier": "bad"}]}
    assert Repo.items[0]["value"] == Decimal("612.5")


def test_cloud_rules_turn_on_ac_when_hot():
    handler = load("cloud_rules_handler")
    service = handler.CloudRulesService(handler.CloudRulesEngine())
    body = {"building_id": "A", "room_id": "A101", "metric": "temperature", "value": 30}
    response = handler.lambda_handler({"body": json.dumps(body)}, None, service)
    decision = json.loads(response["body"])["decisions"][0]
    assert (decision["actuator"], decision["action"]) == ("ac", "on")


def test_query_returns_wrapped_history():
    handler = load("query_handler")

    class Repo:
        def query_history(self, **kwargs):
            return [{"event_id": "e1"}]

    event = {"rawPath": "/v1/history", "queryStringParameters": {"building_id": "A"}}
    response = handler.lambda_handler(event, None, handler.QueryService(Repo()))
    assert json.loads(response["body"])["items"] == [{"event_id": "e1"}]
