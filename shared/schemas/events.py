from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional
from uuid import uuid4

from pydantic import BaseModel, Field


class EventType(str, Enum):
    SENSOR_READING = "sensor_reading"
    SENSOR_AGGREGATE = "sensor_aggregate"
    ANOMALY_DETECTED = "anomaly_detected"
    ACTUATOR_COMMAND = "actuator_command"
    ACTUATOR_ACK = "actuator_ack"
    FOG_HEARTBEAT = "fog_heartbeat"
    FAILOVER_EVENT = "failover_event"
    PREDICTION = "prediction"
    TRACE_SPAN = "trace_span"


class Mode(str, Enum):
    FOG_CLOUD = "fog-cloud"
    CLOUD_ONLY = "cloud-only"


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _uuid() -> str:
    return str(uuid4())


class BaseEvent(BaseModel):
    schema_version: str = "1.0"
    event_id: str = Field(default_factory=_uuid)
    trace_id: str = Field(default_factory=_uuid)
    event_type: EventType
    timestamp: datetime = Field(default_factory=_now_utc)
    mode: Mode = Mode.FOG_CLOUD

    def to_json(self) -> str:
        return self.model_dump_json()

    @classmethod
    def from_json(cls, data: str | bytes) -> "BaseEvent":
        return cls.model_validate_json(data)


class SensorReading(BaseEvent):
    event_type: EventType = EventType.SENSOR_READING
    building_id: str
    room_id: str
    sensor_id: str
    metric: str
    value: float
    unit: str
    fog_id: str


class AggregateStats(BaseModel):
    avg: float
    max: float
    min: float
    count: int


class SensorAggregate(BaseEvent):
    event_type: EventType = EventType.SENSOR_AGGREGATE
    building_id: str
    fog_id: str
    window_seconds: int = 30
    sensor_count: int
    aggregates: dict[str, AggregateStats]


class AnomalyDetected(BaseEvent):
    event_type: EventType = EventType.ANOMALY_DETECTED
    building_id: str
    room_id: str
    sensor_id: str
    metric: str
    value: float
    threshold: float
    fog_id: str
    rule_name: str


class ActuatorCommand(BaseEvent):
    event_type: EventType = EventType.ACTUATOR_COMMAND
    building_id: str
    room_id: str
    actuator_id: str
    actuator_type: str
    action: str  # "on" | "off"
    fog_id: str
    epoch: int = 0


class ActuatorAck(BaseEvent):
    event_type: EventType = EventType.ACTUATOR_ACK
    building_id: str
    room_id: str
    actuator_id: str
    action: str
    success: bool
    fog_id: str


class FogHeartbeat(BaseEvent):
    event_type: EventType = EventType.FOG_HEARTBEAT
    fog_id: str
    building_id: str
    active_sensors: int
    epoch: int
    status: str = "ok"


class FailoverEvent(BaseEvent):
    event_type: EventType = EventType.FAILOVER_EVENT
    failed_fog_id: str
    backup_fog_id: str
    affected_building_id: str
    epoch: int
    coordinator_id: str = "coordinator"


class Prediction(BaseEvent):
    event_type: EventType = EventType.PREDICTION
    building_id: str
    horizon_minutes: int = 5
    predicted_energy_w: float
    actual_energy_w: Optional[float] = None
    model_version: str
    features: dict[str, Any] = {}


class TraceSpan(BaseEvent):
    event_type: EventType = EventType.TRACE_SPAN
    span_name: str
    duration_ms: float
    source: str  # edge | fog | cloud | control-plane
    parent_trace_id: Optional[str] = None
    metadata: dict[str, Any] = {}


EVENT_REGISTRY: dict[EventType, type[BaseEvent]] = {
    EventType.SENSOR_READING: SensorReading,
    EventType.SENSOR_AGGREGATE: SensorAggregate,
    EventType.ANOMALY_DETECTED: AnomalyDetected,
    EventType.ACTUATOR_COMMAND: ActuatorCommand,
    EventType.ACTUATOR_ACK: ActuatorAck,
    EventType.FOG_HEARTBEAT: FogHeartbeat,
    EventType.FAILOVER_EVENT: FailoverEvent,
    EventType.PREDICTION: Prediction,
    EventType.TRACE_SPAN: TraceSpan,
}


def parse_event(data: str | bytes | dict) -> BaseEvent:
    if isinstance(data, dict):
        raw = data
    else:
        import json
        raw = json.loads(data)
    event_type = EventType(raw["event_type"])
    cls = EVENT_REGISTRY[event_type]
    return cls.model_validate(raw)
