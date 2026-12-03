"""
query_handler — GET /v1/events/{id}  GET /v1/history
Full implementation: cloud task (Task #6).
"""
import json
import os
import boto3
from boto3.dynamodb.conditions import Key

dynamodb = boto3.resource("dynamodb", region_name=os.environ.get("AWS_REGION_NAME", "us-east-1"))
TABLE = dynamodb.Table(os.environ["DYNAMODB_TABLE"])


def lambda_handler(event, context):
    path = event.get("rawPath", "")
    params = event.get("queryStringParameters") or {}

    if path.startswith("/v1/events/"):
        event_id = path.split("/v1/events/")[1]
        resp = TABLE.get_item(Key={"event_id": event_id})
        item = resp.get("Item")
        if not item:
            return {"statusCode": 404, "body": json.dumps({"error": "not found"})}
        return {"statusCode": 200, "body": json.dumps(item, default=str)}

    if path == "/v1/history":
        building_id = params.get("building_id")
        limit = int(params.get("limit", 100))

        if building_id:
            resp = TABLE.query(
                IndexName="building_id-timestamp-index",
                KeyConditionExpression=Key("building_id").eq(building_id),
                Limit=limit,
                ScanIndexForward=False,
            )
        else:
            resp = TABLE.scan(Limit=limit)

        return {"statusCode": 200, "body": json.dumps(resp.get("Items", []), default=str)}

    return {"statusCode": 404, "body": json.dumps({"error": "unknown route"})}
