"""Reproducible anomaly scenarios for CampusPulse edge simulation."""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from edge.models.campus import Campus

logger = logging.getLogger(__name__)


@dataclass
class ScenarioResult:
    name: str
    affected_rooms: list[str] = field(default_factory=list)
    description: str = ""


def normal_day(campus: "Campus") -> ScenarioResult:
    """All sensors active, typical occupancy (no intervention)."""
    return ScenarioResult(
        name="normal_day",
        description="Campus operates normally — no anomalies injected",
    )


def high_co2(campus: "Campus", building_id: str = "A", room_id: str = "A101") -> ScenarioResult:
    """Force CO₂ above 1000 ppm threshold by clearing ventilation."""
    classroom = campus.get_classroom(building_id, room_id)
    if classroom is None:
        return ScenarioResult(name="high_co2", description=f"Room {room_id} not found")

    classroom.actuators["ventilation"].state = False
    classroom.co2 = 1150.0
    classroom.occupancy = 25

    logger.info("Scenario high_co2 applied to %s/%s", building_id, room_id)
    return ScenarioResult(
        name="high_co2",
        affected_rooms=[room_id],
        description=f"CO₂={classroom.co2} ppm, ventilation off in {room_id}",
    )


def heat_wave(campus: "Campus", building_id: str = "B") -> ScenarioResult:
    """Raise temperature above 28 °C in all rooms of a building."""
    building = campus.get_building(building_id)
    if building is None:
        return ScenarioResult(name="heat_wave", description=f"Building {building_id} not found")

    affected = []
    for classroom in building.classrooms:
        classroom.temperature = 29.5
        classroom.actuators["ac"].state = False
        affected.append(classroom.room_id)

    logger.info("Scenario heat_wave: building %s (%d rooms)", building_id, len(affected))
    return ScenarioResult(
        name="heat_wave",
        affected_rooms=affected,
        description=f"Temperature=29.5°C, AC off in {len(affected)} rooms of building {building_id}",
    )


def empty_room_high_consumption(
    campus: "Campus", building_id: str = "C", room_id: str = "C101"
) -> ScenarioResult:
    """Simulate an empty room with lights on consuming > 100 W."""
    classroom = campus.get_classroom(building_id, room_id)
    if classroom is None:
        return ScenarioResult(name="empty_room_high_consumption", description=f"Room {room_id} not found")

    classroom.occupancy = 0
    classroom.actuators["lighting"].state = True
    classroom.energy = 150.0

    logger.info("Scenario empty_room applied to %s/%s", building_id, room_id)
    return ScenarioResult(
        name="empty_room_high_consumption",
        affected_rooms=[room_id],
        description=f"Occupancy=0, lighting on, energy={classroom.energy}W in {room_id}",
    )


def sensor_disconnect(
    campus: "Campus", building_id: str = "A", room_id: str = "A102", metric: str = "co2"
) -> ScenarioResult:
    """Disconnect a specific sensor to trigger a 'no readings' alert."""
    classroom = campus.get_classroom(building_id, room_id)
    if classroom is None:
        return ScenarioResult(name="sensor_disconnect", description=f"Room {room_id} not found")

    sensor = classroom.sensors.get(metric)
    if sensor is None:
        return ScenarioResult(name="sensor_disconnect", description=f"Sensor {metric} not found in {room_id}")

    sensor.disconnect()
    logger.info("Scenario sensor_disconnect: %s-%s disconnected", room_id, metric)
    return ScenarioResult(
        name="sensor_disconnect",
        affected_rooms=[room_id],
        description=f"Sensor {room_id}-{metric} disconnected",
    )


def sensor_reconnect(
    campus: "Campus", building_id: str = "A", room_id: str = "A102", metric: str = "co2"
) -> ScenarioResult:
    """Reconnect a previously disconnected sensor."""
    classroom = campus.get_classroom(building_id, room_id)
    if classroom is None:
        return ScenarioResult(name="sensor_reconnect", description=f"Room {room_id} not found")

    sensor = classroom.sensors.get(metric)
    if sensor:
        sensor.reconnect()
    return ScenarioResult(
        name="sensor_reconnect",
        affected_rooms=[room_id],
        description=f"Sensor {room_id}-{metric} reconnected",
    )


SCENARIOS: dict[str, object] = {
    "normal_day": normal_day,
    "high_co2": high_co2,
    "heat_wave": heat_wave,
    "empty_room_high_consumption": empty_room_high_consumption,
    "sensor_disconnect": sensor_disconnect,
    "sensor_reconnect": sensor_reconnect,
}
