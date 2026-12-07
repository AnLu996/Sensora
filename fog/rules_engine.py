from __future__ import annotations

import time
from dataclasses import dataclass, field

from shared.schemas.events import ActuatorCommand, AnomalyDetected, BaseEvent, SensorReading


@dataclass(frozen=True)
class RuleConfig:
    """Thresholds and hysteresis settings for Fog local rules."""

    co2_high: float = 1000.0
    co2_low: float = 800.0
    co2_sustained_count: int = 2

    temp_high: float = 28.0
    temp_low: float = 25.0
    temp_sustained_count: int = 1

    energy_empty_threshold: float = 100.0
    empty_energy_sustained_count: int = 2

    sensor_timeout_seconds: float = 10.0


@dataclass
class _RoomState:
    ventilation_on: bool = False
    co2_high_streak: int = 0

    ac_on: bool = False
    temp_high_streak: int = 0

    lighting_forced_off: bool = False
    empty_energy_streak: int = 0
    last_occupancy: int | None = None


@dataclass
class _SensorWatch:
    building_id: str
    room_id: str
    sensor_id: str
    metric: str
    last_seen: float
    timed_out: bool = False


class RulesEngine:
    """Stateful rule evaluator with hysteresis and sensor-timeout detection."""

    def __init__(
        self,
        fog_id: str,
        epoch: int = 0,
        config: RuleConfig | None = None,
    ) -> None:
        self.fog_id = fog_id
        self.epoch = epoch
        self.config = config or RuleConfig()
        self._rooms: dict[tuple[str, str], _RoomState] = {}
        self._sensors: dict[str, _SensorWatch] = {}

    def forget_sensors(self, building_id: str | None = None) -> None:
        """Deja de vigilar sensores que este nodo ya no atiende (evita falsas alertas)."""
        self._sensors = {
            key: watch for key, watch in self._sensors.items()
            if building_id is not None and watch.building_id != building_id
        }

    def set_epoch(self, epoch: int) -> None:
        self.epoch = epoch

    def evaluate(
        self,
        reading: SensorReading,
        now: float | None = None,
    ) -> list[BaseEvent]:
        """Evaluate a single reading and return emitted commands/anomalies."""
        ts = time.monotonic() if now is None else now
        self._record_sensor(reading, ts)

        room_key = (reading.building_id, reading.room_id)
        state = self._rooms.setdefault(room_key, _RoomState())

        metric = reading.metric
        if metric == "co2":
            return self._eval_co2(reading, state)
        if metric == "temperature":
            return self._eval_temperature(reading, state)
        if metric == "occupancy":
            return self._eval_occupancy(reading, state)
        if metric == "energy":
            return self._eval_energy(reading, state)
        return []

    def check_timeouts(self, now: float | None = None) -> list[AnomalyDetected]:
        """Return AnomalyDetected events for sensors silent beyond timeout."""
        ts = time.monotonic() if now is None else now
        anomalies: list[AnomalyDetected] = []
        timeout = self.config.sensor_timeout_seconds

        for watch in self._sensors.values():
            elapsed = ts - watch.last_seen
            if elapsed >= timeout and not watch.timed_out:
                watch.timed_out = True
                anomalies.append(
                    AnomalyDetected(
                        building_id=watch.building_id,
                        room_id=watch.room_id,
                        sensor_id=watch.sensor_id,
                        metric=watch.metric,
                        value=round(elapsed, 2),
                        threshold=timeout,
                        fog_id=self.fog_id,
                        rule_name="sensor_timeout",
                    )
                )
        return anomalies

    def active_sensor_count(self, now: float | None = None) -> int:
        """Count sensors that have reported within the timeout window."""
        ts = time.monotonic() if now is None else now
        timeout = self.config.sensor_timeout_seconds
        return sum(1 for w in self._sensors.values() if (ts - w.last_seen) < timeout)

    def _record_sensor(self, reading: SensorReading, ts: float) -> None:
        watch = self._sensors.get(reading.sensor_id)
        if watch is None:
            self._sensors[reading.sensor_id] = _SensorWatch(
                building_id=reading.building_id,
                room_id=reading.room_id,
                sensor_id=reading.sensor_id,
                metric=reading.metric,
                last_seen=ts,
            )
        else:
            watch.last_seen = ts
            watch.timed_out = False

    def _eval_co2(self, reading: SensorReading, state: _RoomState) -> list[BaseEvent]:
        events: list[BaseEvent] = []
        if reading.value > self.config.co2_high:
            state.co2_high_streak += 1
            if not state.ventilation_on and state.co2_high_streak >= self.config.co2_sustained_count:
                state.ventilation_on = True
                events.append(self._anomaly(reading, self.config.co2_high, "co2_high"))
                events.append(self._command(reading, "ventilation", "on"))
        else:
            state.co2_high_streak = 0
            if state.ventilation_on and reading.value < self.config.co2_low:
                state.ventilation_on = False
                events.append(self._command(reading, "ventilation", "off"))
        return events

    def _eval_temperature(self, reading: SensorReading, state: _RoomState) -> list[BaseEvent]:
        events: list[BaseEvent] = []
        if reading.value > self.config.temp_high:
            state.temp_high_streak += 1
            if not state.ac_on and state.temp_high_streak >= self.config.temp_sustained_count:
                state.ac_on = True
                events.append(self._anomaly(reading, self.config.temp_high, "temperature_high"))
                events.append(self._command(reading, "ac", "on"))
        else:
            state.temp_high_streak = 0
            if state.ac_on and reading.value < self.config.temp_low:
                state.ac_on = False
                events.append(self._command(reading, "ac", "off"))
        return events

    def _eval_occupancy(self, reading: SensorReading, state: _RoomState) -> list[BaseEvent]:
        occ = int(round(reading.value))
        state.last_occupancy = occ
        if occ > 0:
            state.empty_energy_streak = 0
            if state.lighting_forced_off:
                state.lighting_forced_off = False
                return [self._command(reading, "lighting", "on")]
        return []

    def _eval_energy(self, reading: SensorReading, state: _RoomState) -> list[BaseEvent]:
        events: list[BaseEvent] = []
        if state.last_occupancy == 0 and reading.value > self.config.energy_empty_threshold:
            state.empty_energy_streak += 1
            if (
                not state.lighting_forced_off
                and state.empty_energy_streak >= self.config.empty_energy_sustained_count
            ):
                state.lighting_forced_off = True
                events.append(
                    self._anomaly(reading, self.config.energy_empty_threshold, "empty_room_energy")
                )
                events.append(self._command(reading, "lighting", "off"))
        else:
            state.empty_energy_streak = 0
        return events

    def _anomaly(
        self,
        reading: SensorReading,
        threshold: float,
        rule_name: str,
    ) -> AnomalyDetected:
        return AnomalyDetected(
            trace_id=reading.trace_id,
            building_id=reading.building_id,
            room_id=reading.room_id,
            sensor_id=reading.sensor_id,
            metric=reading.metric,
            value=reading.value,
            threshold=threshold,
            fog_id=self.fog_id,
            rule_name=rule_name,
            mode=reading.mode,
        )

    def _command(
        self,
        reading: SensorReading,
        actuator_type: str,
        action: str,
    ) -> ActuatorCommand:
        return ActuatorCommand(
            trace_id=reading.trace_id,
            building_id=reading.building_id,
            room_id=reading.room_id,
            actuator_id=f"{reading.room_id}-{actuator_type}",
            actuator_type=actuator_type,
            action=action,
            fog_id=self.fog_id,
            epoch=self.epoch,
            mode=reading.mode,
        )
