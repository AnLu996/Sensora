from __future__ import annotations

import time
from dataclasses import dataclass, field

from shared.schemas.events import AggregateStats, SensorAggregate, SensorReading


@dataclass
class _MetricAccumulator:
    total: float = 0.0
    min_val: float = float("inf")
    max_val: float = float("-inf")
    count: int = 0

    def add(self, value: float) -> None:
        self.total += value
        if value < self.min_val:
            self.min_val = value
        if value > self.max_val:
            self.max_val = value
        self.count += 1

    def to_stats(self) -> AggregateStats:
        return AggregateStats(
            avg=round(self.total / self.count, 4),
            max=round(self.max_val, 4),
            min=round(self.min_val, 4),
            count=self.count,
        )


@dataclass
class _BuildingWindow:
    window_start: float
    sensors: set[str] = field(default_factory=set)
    metrics: dict[str, _MetricAccumulator] = field(default_factory=dict)


class WindowAggregator:
    """Tumbling-window aggregator producing SensorAggregate events per building."""

    def __init__(self, fog_id: str, window_seconds: int = 30) -> None:
        if window_seconds <= 0:
            raise ValueError("window_seconds must be positive")
        self.fog_id = fog_id
        self.window_seconds = window_seconds
        self._windows: dict[str, _BuildingWindow] = {}

    def add(self, reading: SensorReading, now: float | None = None) -> None:
        ts = time.monotonic() if now is None else now
        win = self._windows.get(reading.building_id)
        if win is None:
            win = _BuildingWindow(window_start=ts)
            self._windows[reading.building_id] = win

        win.sensors.add(reading.sensor_id)
        acc = win.metrics.get(reading.metric)
        if acc is None:
            acc = _MetricAccumulator()
            win.metrics[reading.metric] = acc
        acc.add(reading.value)

    def flush_if_ready(self, now: float | None = None) -> list[SensorAggregate]:
        """Flush buildings whose current window elapsed >= window_seconds."""
        ts = time.monotonic() if now is None else now
        ready = [
            b_id
            for b_id, win in self._windows.items()
            if win.metrics and (ts - win.window_start) >= self.window_seconds
        ]
        return [self._flush_building(b_id, ts) for b_id in ready]

    def flush_all(self, now: float | None = None) -> list[SensorAggregate]:
        """Force-flush all buildings that currently hold buffered readings."""
        ts = time.monotonic() if now is None else now
        buildings = [b_id for b_id, win in self._windows.items() if win.metrics]
        return [self._flush_building(b_id, ts) for b_id in buildings]

    def _flush_building(self, building_id: str, ts: float) -> SensorAggregate:
        win = self._windows[building_id]
        aggregates = {metric: acc.to_stats() for metric, acc in win.metrics.items()}
        event = SensorAggregate(
            building_id=building_id,
            fog_id=self.fog_id,
            window_seconds=self.window_seconds,
            sensor_count=len(win.sensors),
            aggregates=aggregates,
        )
        # Reset window cleanly for the next interval
        self._windows[building_id] = _BuildingWindow(window_start=ts)
        return event
