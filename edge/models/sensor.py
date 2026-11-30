
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import uuid4


@dataclass
class Sensor:
    sensor_id: str
    building_id: str
    room_id: str
    metric: str
    unit: str
    active: bool = True

    def read(self, value, mode="fog-cloud"):
        if not self.active:
            return None

        return {
            "schema_version": "1.0",
            "event_id": str(uuid4()),
            "trace_id": str(uuid4()),
            "event_type": "sensor_reading",
            "timestamp": datetime.now(
                timezone.utc
            ).isoformat(),
            "building_id": self.building_id,
            "room_id": self.room_id,
            "sensor_id": self.sensor_id,
            "metric": self.metric,
            "value": value,
            "unit": self.unit,
            "fog_id": f"fog-{self.building_id.lower()}",
            "mode": mode
        }

    def disconnect(self):
        self.active = False

    def reconnect(self):
        self.active = True
