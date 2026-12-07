from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from shared.schemas.events import FailoverEvent, FogHeartbeat


@dataclass
class FogNodeState:
    fog_id: str
    buildings: list[str]
    status: str = "unknown"  # unknown | online | failed
    epoch: int = 0
    active_sensors: int = 0
    last_heartbeat_at: float | None = None
    last_heartbeat_iso: str | None = None
    remote_metrics: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "fog_id": self.fog_id,
            "buildings": list(self.buildings),
            "status": self.status,
            "epoch": self.epoch,
            "active_sensors": self.active_sensors,
            "last_heartbeat_iso": self.last_heartbeat_iso,
            "remote_metrics": dict(self.remote_metrics),
        }


class FogCoordinator:
    """Monitors Fog heartbeats and triggers epoch-based failover reassignment."""

    def __init__(
        self,
        initial_topology: dict[str, list[str]] | None = None,
        failover_timeout: float = 6.0,
    ) -> None:
        topology = initial_topology or {
            "fog-a": ["A"],
            "fog-b": ["B"],
            "fog-c": ["C"],
        }
        self.failover_timeout = failover_timeout
        self.epoch = 0
        self._nodes: dict[str, FogNodeState] = {
            fog_id: FogNodeState(fog_id=fog_id, buildings=list(buildings))
            for fog_id, buildings in topology.items()
        }
        self._failovers: deque[dict[str, Any]] = deque(maxlen=50)
        self._primaries = {fog_id: list(buildings) for fog_id, buildings in topology.items()}
        self._releases: list[tuple[str, dict[str, Any]]] = []

    def record_heartbeat(
        self,
        hb: FogHeartbeat,
        now: float | None = None,
    ) -> FogNodeState:
        ts = time.monotonic() if now is None else now
        buildings = [b.strip() for b in hb.building_id.split(",") if b.strip()]
        node = self._nodes.get(hb.fog_id)
        if node is None:
            node = FogNodeState(fog_id=hb.fog_id, buildings=buildings)
            self._nodes[hb.fog_id] = node
        elif buildings:
            if node.status == "failed":
                self._restore_primary(node)
            for b in buildings:
                if b not in node.buildings and not self._owned_by_online_primary(b, hb.fog_id):
                    node.buildings.append(b)

        node.status = "online"
        node.epoch = max(node.epoch, hb.epoch)
        self.epoch = max(self.epoch, node.epoch)
        node.active_sensors = hb.active_sensors
        node.last_heartbeat_at = ts
        node.last_heartbeat_iso = hb.timestamp.isoformat()
        return node

    def _restore_primary(self, node: FogNodeState) -> None:
        """El nodo primario volvió: recupera sus edificios y los respaldos los sueltan."""
        for building_id in self._primaries.get(node.fog_id, []):
            self.epoch += 1
            for other in self._nodes.values():
                if other is not node and building_id in other.buildings:
                    other.buildings.remove(building_id)
                    self._releases.append((other.fog_id, {
                        "action": "release_building",
                        "building_id": building_id,
                        "epoch": self.epoch,
                    }))
            if building_id not in node.buildings:
                node.buildings.append(building_id)

    def _owned_by_online_primary(self, building_id: str, fog_id: str) -> bool:
        """Evita que un heartbeat atrasado del respaldo vuelva a reclamar el edificio."""
        return any(
            other != fog_id and building_id in owned and self._nodes[other].status == "online"
            for other, owned in self._primaries.items()
        )

    def pop_releases(self) -> list[tuple[str, dict[str, Any]]]:
        releases, self._releases = self._releases, []
        return releases

    def update_remote_metrics(self, fog_id: str, metrics: dict[str, Any]) -> None:
        node = self._nodes.get(fog_id)
        if node is not None:
            node.remote_metrics = metrics

    def check_failovers(
        self,
        now: float | None = None,
    ) -> list[tuple[str, FailoverEvent, dict[str, Any]]]:
        """Detect silent Fog nodes and reassign their buildings to healthy backups."""
        ts = time.monotonic() if now is None else now
        actions: list[tuple[str, FailoverEvent, dict[str, Any]]] = []

        timed_out = [
            node
            for node in self._nodes.values()
            if node.status == "online"
            and node.last_heartbeat_at is not None
            and (ts - node.last_heartbeat_at) >= self.failover_timeout
        ]
        if not timed_out:
            return actions

        for failed in timed_out:
            failed.status = "failed"
            orphaned = list(failed.buildings)
            if not orphaned:
                continue

            backup = self._pick_backup(exclude_fog_id=failed.fog_id)
            if backup is None:
                continue

            for building_id in orphaned:
                self.epoch += 1
                backup.epoch = self.epoch
                if building_id not in backup.buildings:
                    backup.buildings.append(building_id)
                failed.buildings = [b for b in failed.buildings if b != building_id]

                event = FailoverEvent(
                    failed_fog_id=failed.fog_id,
                    backup_fog_id=backup.fog_id,
                    affected_building_id=building_id,
                    epoch=self.epoch,
                )
                self._failovers.appendleft(event.model_dump(mode="json"))
                cmd_payload = {
                    "action": "assign_building",
                    "building_id": building_id,
                    "epoch": self.epoch,
                    "failed_fog_id": failed.fog_id,
                }
                actions.append((backup.fog_id, event, cmd_payload))

        return actions

    def _pick_backup(self, exclude_fog_id: str) -> FogNodeState | None:
        candidates = [
            node
            for node in self._nodes.values()
            if node.fog_id != exclude_fog_id and node.status == "online"
        ]
        if not candidates:
            return None
        return min(candidates, key=lambda n: (len(n.buildings), n.fog_id))

    def get_architecture_snapshot(self) -> dict[str, Any]:
        return {
            "epoch": self.epoch,
            "failover_timeout_seconds": self.failover_timeout,
            "nodes": [node.to_dict() for node in sorted(self._nodes.values(), key=lambda n: n.fog_id)],
            "recent_failovers": list(self._failovers),
        }
