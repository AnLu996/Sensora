from __future__ import annotations

import time

from shared.schemas.events import FogHeartbeat


class HeartbeatManager:
    """Emits periodic FogHeartbeat events with epoch and active sensor count."""

    def __init__(
        self,
        fog_id: str,
        building_id: str,
        interval_seconds: float = 2.0,
        epoch: int = 0,
    ) -> None:
        if interval_seconds <= 0:
            raise ValueError("interval_seconds must be positive")
        self.fog_id = fog_id
        self.buildings: list[str] = [b.strip() for b in building_id.split(",") if b.strip()]
        self.interval_seconds = interval_seconds
        self.epoch = epoch
        self._last_emitted_at: float | None = None

    @property
    def building_label(self) -> str:
        return ",".join(self.buildings)

    def apply_failover(self, new_building_id: str, new_epoch: int) -> None:
        if new_epoch > self.epoch:
            self.epoch = new_epoch
        if new_building_id and new_building_id not in self.buildings:
            self.buildings.append(new_building_id)

    def release(self, building_id: str) -> None:
        if building_id in self.buildings:
            self.buildings.remove(building_id)

    def build_heartbeat(self, active_sensors: int, status: str = "ok") -> FogHeartbeat:
        return FogHeartbeat(
            fog_id=self.fog_id,
            building_id=self.building_label,
            active_sensors=active_sensors,
            epoch=self.epoch,
            status=status,
        )

    def maybe_emit(
        self,
        active_sensors: int,
        now: float | None = None,
        status: str = "ok",
    ) -> FogHeartbeat | None:
        ts = time.monotonic() if now is None else now
        if (
            self._last_emitted_at is not None
            and (ts - self._last_emitted_at) < self.interval_seconds
        ):
            return None
        self._last_emitted_at = ts
        return self.build_heartbeat(active_sensors=active_sensors, status=status)
