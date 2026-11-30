
import json
import random
import time

from datetime import datetime, timezone
from uuid import uuid4


def generate_temperature():
    return round(random.uniform(20.0, 28.0), 2)


def create_event():
    event = {
        "schema_version": "1.0",
        "event_id": str(uuid4()),
        "trace_id": str(uuid4()),
        "event_type": "sensor_reading",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "building_id": "A",
        "room_id": "A101",
        "sensor_id": "A101-temperature",
        "metric": "temperature",
        "value": generate_temperature(),
        "unit": "C",
        "fog_id": "fog-a",
        "mode": "fog-cloud"
    }

    return event


def main():
    print("CampusPulse - Edge Simulator")
    print("Sensor: A101-temperature")
    print("Press Ctrl+C to stop.\n")

    try:
        while True:
            event = create_event()
            print(json.dumps(event, indent=2))
            time.sleep(2)

    except KeyboardInterrupt:
        print("\nSimulator stopped.")


if __name__ == "__main__":
    main()
