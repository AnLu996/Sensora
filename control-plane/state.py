from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from shared.schemas.events import (
    ActuatorAck,
    ActuatorCommand,
    AnomalyDetected,
    BaseEvent,
    FailoverEvent,
    SensorAggregate,
    SensorReading,
    RoomControlCommand,
    RoomControlAck,
    SystemControlAck,
)


@dataclass
class RoomSnapshot:
    building_id: str
    room_id: str
    metrics: dict[str, float] = field(default_factory=dict)
    units: dict[str, str] = field(default_factory=dict)
    metric_updated_at: dict[str, str] = field(default_factory=dict)
    actuators: dict[str, bool] = field(
        default_factory=lambda: {"ventilation": False, "ac": False, "lighting": True}
    )
    last_updated: str | None = None
    last_reading_at: str | None = None
    sensor_enabled: dict[str, bool] = field(default_factory=lambda: {
        "temperature": True, "co2": True, "occupancy": True, "energy": True
    })
    manual_control: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "building_id": self.building_id,
            "room_id": self.room_id,
            "metrics": dict(self.metrics),
            "units": dict(self.units),
            "metric_updated_at": dict(self.metric_updated_at),
            "actuators": dict(self.actuators),
            "last_updated": self.last_updated,
            "last_reading_at": self.last_reading_at,
            "sensor_enabled": dict(self.sensor_enabled),
            "manual_control": self.manual_control,
        }


class CampusStateStore:
    """In-memory live campus state + bounded local event history (Cloud fallback)."""

    def __init__(self, max_events: int = 1000) -> None:
        self._rooms: dict[tuple[str, str], RoomSnapshot] = {}
        self._events: deque[dict[str, Any]] = deque(maxlen=max_events)
        self._events_by_id: dict[str, dict[str, Any]] = {}
        self._counts_by_type: dict[str, int] = {}
        self._active_sensors: dict[str, str] = {}
        self._anomalies: deque[dict[str, Any]] = deque(maxlen=100)
        self.simulation_paused: bool | None = None
        self.processing_mode: str = "fog-cloud"

    def apply_event(self, event: BaseEvent) -> dict[str, Any]:
        serialized = event.model_dump(mode="json")
        self._record_event(serialized)

        if isinstance(event, SensorReading):
            room = self._get_or_create_room(event.building_id, event.room_id)
            room.metrics[event.metric] = event.value
            room.units[event.metric] = event.unit
            room.metric_updated_at[event.metric] = serialized["timestamp"]
            room.last_updated = serialized["timestamp"]
            room.last_reading_at = serialized["timestamp"]
            self._active_sensors[event.sensor_id] = serialized["timestamp"]
        elif isinstance(event, ActuatorCommand):
            room = self._get_or_create_room(event.building_id, event.room_id)
            # An issued command is not a confirmed physical/virtual state.
            # Keep it in event history; only a successful Edge ACK changes the snapshot.
        elif isinstance(event, RoomControlCommand):
            self._get_or_create_room(event.building_id, event.room_id)
        elif isinstance(event, RoomControlAck):
            room = self._get_or_create_room(event.building_id, event.room_id)
            if event.success and event.control == "sensor" and event.sensor_metric is not None:
                room.sensor_enabled[event.sensor_metric] = bool(event.enabled)
            if event.success and event.control == "mode" and event.manual is not None:
                room.manual_control = event.manual
        elif isinstance(event, SystemControlAck):
            if event.success:
                self.simulation_paused = event.paused
                if event.mode is not None:
                    self.processing_mode = event.mode.value
        elif isinstance(event, ActuatorAck):
            room = self._get_or_create_room(event.building_id, event.room_id)
            if event.success:
                # actuator_id is formatted as "{room_id}-{actuator_type}"
                actuator_type = event.actuator_id.removeprefix(f"{event.room_id}-")
                room.actuators[actuator_type] = event.action == "on"
            room.last_updated = serialized["timestamp"]
        elif isinstance(event, AnomalyDetected):
            self._anomalies.appendleft(serialized)
        elif isinstance(event, (SensorAggregate, FailoverEvent)):
            pass

        return serialized

    def _get_or_create_room(self, building_id: str, room_id: str) -> RoomSnapshot:
        key = (building_id, room_id)
        room = self._rooms.get(key)
        if room is None:
            room = RoomSnapshot(building_id=building_id, room_id=room_id)
            self._rooms[key] = room
        return room

    def _record_event(self, serialized: dict[str, Any]) -> None:
        event_id = serialized["event_id"]
        if event_id in self._events_by_id:
            return
        if len(self._events) == self._events.maxlen and self._events:
            oldest = self._events[-1]
            self._events_by_id.pop(oldest["event_id"], None)
        self._events.appendleft(serialized)
        self._events_by_id[event_id] = serialized
        ev_type = serialized["event_type"]
        self._counts_by_type[ev_type] = self._counts_by_type.get(ev_type, 0) + 1

    def get_campus_snapshot(self) -> dict[str, Any]:
        buildings: dict[str, list[dict[str, Any]]] = {}
        for (_, _), room in sorted(self._rooms.items()):
            buildings.setdefault(room.building_id, []).append(room.to_dict())

        building_summaries = []
        total_energy = 0.0
        total_occupancy = 0
        for b_id, rooms in sorted(buildings.items()):
            b_energy = round(sum(r["metrics"].get("energy", 0.0) for r in rooms), 2)
            b_occ = int(sum(r["metrics"].get("occupancy", 0) for r in rooms))
            temps = [r["metrics"]["temperature"] for r in rooms if "temperature" in r["metrics"]]
            co2s = [r["metrics"]["co2"] for r in rooms if "co2" in r["metrics"]]
            total_energy += b_energy
            total_occupancy += b_occ
            building_summaries.append(
                {
                    "building_id": b_id,
                    "room_count": len(rooms),
                    "avg_temperature": round(sum(temps) / len(temps), 2) if temps else None,
                    "avg_co2": round(sum(co2s) / len(co2s), 2) if co2s else None,
                    "total_occupancy": b_occ,
                    "total_energy_w": b_energy,
                    "rooms": rooms,
                }
            )

        return {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "building_count": len(building_summaries),
            "room_count": len(self._rooms),
            "total_occupancy": total_occupancy,
            "total_energy_w": round(total_energy, 2),
            "buildings": building_summaries,
            "recent_anomalies": list(self._anomalies)[:10],
        }

    def get_metrics_summary(self) -> dict[str, Any]:
        return {
            "total_events_stored": len(self._events),
            "counts_by_type": dict(self._counts_by_type),
            "known_sensors": len(self._active_sensors),
            "known_rooms": len(self._rooms),
        }

    def query_events(
        self,
        building_id: str | None = None,
        event_type: str | None = None,
        trace_id: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        for ev in self._events:
            if building_id and ev.get("building_id") != building_id:
                continue
            if event_type and ev.get("event_type") != event_type:
                continue
            if trace_id and ev.get("trace_id") != trace_id:
                continue
            results.append(ev)
            if len(results) >= limit:
                break
        return results

    def get_event(self, event_id: str) -> dict[str, Any] | None:
        return self._events_by_id.get(event_id)
