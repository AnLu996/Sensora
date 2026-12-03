"""
ingest_handler — POST /v1/events
Validates the event payload and publishes it to SQS.
Full implementation: cloud task (Task #6).
"""
import json
import os
import boto3

sqs = boto3.client("sqs", region_name=os.environ.get("AWS_REGION_NAME", "us-east-1"))
QUEUE_URL = os.environ["SQS_QUEUE_URL"]


def lambda_handler(event, context):
    try:
        body = json.loads(event.get("body", "{}"))
    except json.JSONDecodeError:
        return {"statusCode": 400, "body": json.dumps({"error": "invalid JSON"})}

    if "event_id" not in body or "event_type" not in body:
        return {"statusCode": 400, "body": json.dumps({"error": "missing required fields"})}

    sqs.send_message(
        QueueUrl=QUEUE_URL,
        MessageBody=json.dumps(body),
        MessageDeduplicationId=None,
        MessageGroupId=None,
    )

    return {
        "statusCode": 202,
        "body": json.dumps({"accepted": True, "event_id": body["event_id"]}),
    }
