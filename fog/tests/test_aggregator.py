import pytest

from fog.aggregator import WindowAggregator
from shared.schemas.events import SensorReading


def _reading(room_id: str, metric: str, value: float, building_id: str = "A") -> SensorReading:
    return SensorReading(
        building_id=building_id,
        room_id=room_id,
        sensor_id=f"{room_id}-{metric}",
        metric=metric,
        value=value,
        unit=metric,
        fog_id="fog-a",
    )


def test_window_aggregator_computes_stats_and_resets():
    """Verifica que el agregador espera la ventana de 30 s, calcula avg/min/max/count por métrica y se reinicia al vaciar."""
    agg = WindowAggregator("fog-a", window_seconds=30)

    agg.add(_reading("A101", "temperature", 20.0), now=0.0)
    agg.add(_reading("A102", "temperature", 26.0), now=10.0)
    agg.add(_reading("A101", "co2", 500.0), now=20.0)

    # Not ready yet before 30s
    assert agg.flush_if_ready(now=29.9) == []

    # Ready at 30s
    flushed = agg.flush_if_ready(now=30.0)
    assert len(flushed) == 1
    event = flushed[0]
    assert event.building_id == "A"
    assert event.fog_id == "fog-a"
    assert event.window_seconds == 30
    assert event.sensor_count == 3
    assert event.aggregates["temperature"].avg == 23.0
    assert event.aggregates["temperature"].min == 20.0
    assert event.aggregates["temperature"].max == 26.0
    assert event.aggregates["temperature"].count == 2
    assert event.aggregates["co2"].count == 1

    # Window reset: nothing to flush again until new readings arrive
    assert agg.flush_if_ready(now=70.0) == []


def test_window_aggregator_invalid_window():
    """Comprueba que configurar una ventana de agregación <= 0 lanza `ValueError`."""
    with pytest.raises(ValueError):
        WindowAggregator("fog-a", window_seconds=0)
