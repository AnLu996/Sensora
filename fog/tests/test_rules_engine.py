from fog.rules_engine import RuleConfig, RulesEngine
from shared.schemas.events import ActuatorCommand, AnomalyDetected, SensorReading


def _reading(
    metric: str,
    value: float,
    room_id: str = "A101",
    building_id: str = "A",
    unit: str = "",
) -> SensorReading:
    return SensorReading(
        building_id=building_id,
        room_id=room_id,
        sensor_id=f"{room_id}-{metric}",
        metric=metric,
        value=value,
        unit=unit or metric,
        fog_id="fog-a",
    )


def test_co2_sustained_and_hysteresis():
    """Verifica regla de CO₂: requiere 2 lecturas sostenidas >1000 ppm para encender ventilación, mantiene estado en banda 800-1000 y apaga <800."""
    engine = RulesEngine("fog-a", config=RuleConfig(co2_high=1000.0, co2_low=800.0, co2_sustained_count=2))

    # First spike above 1000 does not trigger yet (needs sustained count = 2)
    assert engine.evaluate(_reading("co2", 1100.0), now=1.0) == []

    # Second consecutive spike triggers AnomalyDetected + ventilation ON
    events = engine.evaluate(_reading("co2", 1150.0), now=3.0)
    assert len(events) == 2
    assert isinstance(events[0], AnomalyDetected)
    assert events[0].rule_name == "co2_high"
    assert isinstance(events[1], ActuatorCommand)
    assert events[1].actuator_type == "ventilation"
    assert events[1].action == "on"

    # Value drops into hysteresis deadband (800..1000): ventilation stays ON
    assert engine.evaluate(_reading("co2", 900.0), now=5.0) == []

    # Value drops below 800: ventilation turns OFF
    off_events = engine.evaluate(_reading("co2", 750.0), now=7.0)
    assert len(off_events) == 1
    assert isinstance(off_events[0], ActuatorCommand)
    assert off_events[0].actuator_type == "ventilation"
    assert off_events[0].action == "off"


def test_temperature_rule_with_hysteresis():
    """Verifica regla térmica: temperatura >28 °C enciende AC, banda 25-28 °C no cambia nada y <25 °C apaga AC."""
    engine = RulesEngine("fog-a")

    events = engine.evaluate(_reading("temperature", 29.5, unit="C"), now=1.0)
    assert len(events) == 2
    assert events[0].rule_name == "temperature_high"
    assert events[1].actuator_type == "ac"
    assert events[1].action == "on"

    # Inside hysteresis band (25..28): no change
    assert engine.evaluate(_reading("temperature", 26.5, unit="C"), now=3.0) == []

    # Below 25: AC turns OFF
    off_events = engine.evaluate(_reading("temperature", 24.0, unit="C"), now=5.0)
    assert len(off_events) == 1
    assert off_events[0].actuator_type == "ac"
    assert off_events[0].action == "off"


def test_empty_room_high_energy_turns_off_lighting():
    """Verifica regla de ahorro: aula vacía (ocupación=0) con consumo sostenido >100 W apaga iluminación y la restaura al entrar personas."""
    engine = RulesEngine("fog-a")

    engine.evaluate(_reading("occupancy", 0, unit="people"), now=1.0)
    assert engine.evaluate(_reading("energy", 180.0, unit="W"), now=2.0) == []

    events = engine.evaluate(_reading("energy", 175.0, unit="W"), now=4.0)
    assert len(events) == 2
    assert events[0].rule_name == "empty_room_energy"
    assert events[1].actuator_type == "lighting"
    assert events[1].action == "off"

    # When people enter, lighting restores
    restore = engine.evaluate(_reading("occupancy", 5, unit="people"), now=6.0)
    assert len(restore) == 1
    assert restore[0].actuator_type == "lighting"
    assert restore[0].action == "on"


def test_sensor_timeout_detection_and_recovery():
    """Verifica detección de sensores caídos: tras >=10 s sin lecturas emite una sola anomalía `sensor_timeout` y se recupera al recibir nuevos datos."""
    engine = RulesEngine("fog-a", config=RuleConfig(sensor_timeout_seconds=10.0))

    engine.evaluate(_reading("temperature", 22.0), now=0.0)
    assert engine.active_sensor_count(now=5.0) == 1
    assert engine.check_timeouts(now=9.5) == []

    # At >= 10s without reading, timeout anomaly fires once
    anomalies = engine.check_timeouts(now=10.5)
    assert len(anomalies) == 1
    assert anomalies[0].rule_name == "sensor_timeout"
    assert engine.active_sensor_count(now=10.5) == 0

    # Does not re-fire repeatedly while still disconnected
    assert engine.check_timeouts(now=15.0) == []

    # Recovers when sensor sends again
    engine.evaluate(_reading("temperature", 22.5), now=16.0)
    assert engine.active_sensor_count(now=16.5) == 1
    assert engine.check_timeouts(now=27.0)[0].rule_name == "sensor_timeout"
