"""
cloud_rules_handler — POST /v1/decisions
Applies Fog-equivalent rules in Cloud-only mode.
Full implementation: cloud task (Task #6).
"""
import json

RULES = {
    "co2":         {"threshold": 1000.0, "actuator": "ventilation", "action": "on"},
    "temperature": {"threshold": 28.0,   "actuator": "ac",          "action": "on"},
}


def lambda_handler(event, context):
    try:
        body = json.loads(event.get("body", "{}"))
    except json.JSONDecodeError:
        return {"statusCode": 400, "body": json.dumps({"error": "invalid JSON"})}

    metric = body.get("metric")
    value = body.get("value")
    room_id = body.get("room_id")
    building_id = body.get("building_id")

    if metric not in RULES or value is None:
        return {"statusCode": 200, "body": json.dumps({"decision": None})}

    rule = RULES[metric]
    triggered = float(value) > rule["threshold"]

    decision = {
        "room_id": room_id,
        "building_id": building_id,
        "metric": metric,
        "value": value,
        "actuator": rule["actuator"],
        "action": rule["action"] if triggered else "off",
        "triggered": triggered,
    }

    return {"statusCode": 200, "body": json.dumps({"decision": decision})}
