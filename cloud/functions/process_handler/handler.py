"""
process_handler — SQS consumer
Idempotently persists events to DynamoDB.
Full implementation: cloud task (Task #6).
"""
import json
import os
import time
import boto3
from boto3.dynamodb.conditions import Attr
from botocore.exceptions import ClientError

dynamodb = boto3.resource("dynamodb", region_name=os.environ.get("AWS_REGION_NAME", "us-east-1"))
TABLE = dynamodb.Table(os.environ["DYNAMODB_TABLE"])
TTL_DAYS = 7


def lambda_handler(event, context):
    failures = []

    for record in event.get("Records", []):
        item_id = record["messageId"]
        try:
            body = json.loads(record["body"])
            body["ttl"] = int(time.time()) + TTL_DAYS * 86400

            TABLE.put_item(
                Item=body,
                # Idempotency: skip if event_id already exists
                ConditionExpression=Attr("event_id").not_exists(),
            )
        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                pass  # duplicate — already persisted
            else:
                failures.append({"itemIdentifier": item_id})
        except Exception:
            failures.append({"itemIdentifier": item_id})

    return {"batchItemFailures": failures}
