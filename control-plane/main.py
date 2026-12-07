from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

# Ensure both repo root (shared/) and control-plane/ sibling modules resolve
_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
for _p in (str(_ROOT), str(_HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import uvicorn
from cloud_client import CloudProxyClient
from failover import FogCoordinator
from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from mqtt_bridge import ControlPlaneMqttBridge
from pydantic import BaseModel, Field, model_validator
from typing import Literal
from state import CampusStateStore

from shared.config import settings
from shared.schemas.events import ActuatorCommand, BaseEvent, FogHeartbeat, Mode, RoomControlCommand, SystemControlCommand
from shared.schemas.mqtt_topics import MqttTopics

logger = logging.getLogger(__name__)


def _parse_fog_urls(raw: str) -> dict[str, str]:
    """Parse 'fog-a=http://localhost:8001,fog-b=http://localhost:8002' env format."""
    urls: dict[str, str] = {}
    for entry in raw.split(","):
        entry = entry.strip()
        if "=" in entry:
            k, v = entry.split("=", 1)
            if k.strip() and v.strip():
                urls[k.strip()] = v.strip()
    return urls


class ActuatorRequest(BaseModel):
    building_id: str
    room_id: str
    actuator_type: str
    action: str  # "on" | "off"


class EnvironmentRequest(BaseModel):
    building_id: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    room_id: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    occupancy: int | None = Field(default=None, ge=0, le=40)
    temperature: float | None = Field(default=None, ge=10, le=45, allow_inf_nan=False)
    co2: float | None = Field(default=None, ge=350, le=5000, allow_inf_nan=False)

    @model_validator(mode="after")
    def require_input(self):
        if all(value is None for value in (self.occupancy, self.temperature, self.co2)):
            raise ValueError("Provide at least one input")
        return self


class SensorStateRequest(BaseModel):
    building_id: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    room_id: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    metric: Literal["temperature", "co2", "occupancy", "energy"]
    enabled: bool


class RoomModeRequest(BaseModel):
    building_id: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    room_id: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    manual: bool


class SimulationRequest(BaseModel):
    paused: bool


class ModeRequest(BaseModel):
    mode: Mode


class ToggleRequest(BaseModel):
    enabled: bool


class PredictionRequest(BaseModel):
    building_id: str
    features: dict[str, Any] = {}


class WebSocketHub:
    """Tracks active WebSocket clients and broadcasts JSON events."""

    def __init__(self) -> None:
        self._clients: set[WebSocket] = set()

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self._clients.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        self._clients.discard(ws)

    @property
    def client_count(self) -> int:
        return len(self._clients)

    async def broadcast(self, message: dict[str, Any]) -> None:
        dead: list[WebSocket] = []
        for ws in list(self._clients):
            try:
                await ws.send_json(message)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._clients.discard(ws)


class ControlPlaneService:
    """Orchestrates live campus state, Fog failover, Cloud fallback, and WS broadcast."""

    def __init__(
        self,
        mqtt_host: str | None = None,
        mqtt_port: int | None = None,
        api_gateway_url: str | None = None,
        fog_urls: dict[str, str] | None = None,
        failover_timeout: float | None = None,
        enable_mqtt: bool = True,
    ) -> None:
        self.state = CampusStateStore()
        self.coordinator = FogCoordinator(
            failover_timeout=failover_timeout or settings.fog_failover_timeout,
        )
        default_fog_urls = _parse_fog_urls(os.environ.get("CONTROL_PLANE_FOG_URLS", ""))
        self.cloud = CloudProxyClient(
            state_store=self.state,
            api_gateway_url=(
                settings.api_gateway_url if api_gateway_url is None else api_gateway_url
            ),
            aws_region=settings.aws_region,
            fog_urls=default_fog_urls if fog_urls is None else fog_urls,
        )
        self.ws_hub = WebSocketHub()

        self._loop: asyncio.AbstractEventLoop | None = None
        self._queue: asyncio.Queue[BaseEvent] = asyncio.Queue()
        self.mqtt: ControlPlaneMqttBridge | None = None
        if enable_mqtt:
            self.mqtt = ControlPlaneMqttBridge(
                host=mqtt_host or settings.mqtt_host,
                port=mqtt_port or settings.mqtt_port,
                keepalive=settings.mqtt_keepalive,
                on_event=self._enqueue_from_mqtt,
            )

    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        if self.mqtt is not None:
            self.mqtt.connect()

    async def stop(self) -> None:
        if self.mqtt is not None:
            self.mqtt.disconnect()
        await self.cloud.close()

    def _enqueue_from_mqtt(self, event: BaseEvent) -> None:
        if self._loop is not None and not self._loop.is_closed():
            self._loop.call_soon_threadsafe(self._queue.put_nowait, event)

    async def handle_event(
        self,
        event: BaseEvent,
        now: float | None = None,
    ) -> dict[str, Any]:
        if isinstance(event, FogHeartbeat):
            self.coordinator.record_heartbeat(event, now=now)
        serialized = self.state.apply_event(event)
        await self.ws_hub.broadcast({"type": "event", "event": serialized})
        return serialized

    async def tick(self, now: float | None = None) -> dict[str, int]:
        drained = 0
        while not self._queue.empty():
            event = self._queue.get_nowait()
            await self.handle_event(event, now=now)
            drained += 1

        for fog_id, payload in self.coordinator.pop_releases():
            if self.mqtt is not None:
                self.mqtt.publish_json(MqttTopics.fog_command(fog_id), payload)

        failover_actions = self.coordinator.check_failovers(now=now)
        for backup_fog_id, failover_event, cmd_payload in failover_actions:
            if self.mqtt is not None:
                self.mqtt.publish_json(MqttTopics.fog_command(backup_fog_id), cmd_payload, qos=1)
                self.mqtt.publish_event(MqttTopics.FAILOVER, failover_event, qos=1)
            serialized = self.state.apply_event(failover_event)
            await self.ws_hub.broadcast({"type": "failover", "event": serialized})

        return {"drained": drained, "failovers": len(failover_actions)}

    async def get_health(self) -> dict[str, Any]:
        cloud_verified = await self.cloud.check_cloud_reachable()
        return {
            "status": "ok",
            "mqtt_connected": self.mqtt.is_connected if self.mqtt else False,
            "cloud_mode": "cloud" if self.cloud.cloud_enabled else "local-mock",
            "cloud_verified": cloud_verified,
            "ws_clients": self.ws_hub.client_count,
            "simulation_paused": self.state.simulation_paused,
            "processing_mode": self.state.processing_mode,
        }


def create_app(service: ControlPlaneService | None = None) -> FastAPI:
    svc = service or ControlPlaneService()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await svc.start()
        stop_event = asyncio.Event()

        async def _loop() -> None:
            while not stop_event.is_set():
                try:
                    await svc.tick()
                except Exception as exc:
                    logger.exception("Control Plane tick error: %s", exc)
                await asyncio.sleep(0.25)

        task = asyncio.create_task(_loop())
        try:
            yield
        finally:
            stop_event.set()
            await task
            await svc.stop()

    app = FastAPI(title="CampusPulse Control Plane", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health")
    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        return await svc.get_health()

    @app.get("/api/campus")
    async def get_campus() -> dict[str, Any]:
        return svc.state.get_campus_snapshot()

    @app.get("/api/architecture")
    async def get_architecture() -> dict[str, Any]:
        remote_metrics = await svc.cloud.fetch_fog_metrics()
        for fog_id, metrics in remote_metrics.items():
            svc.coordinator.update_remote_metrics(fog_id, metrics)
        arch = svc.coordinator.get_architecture_snapshot()
        arch["cloud_mode"] = "cloud" if svc.cloud.cloud_enabled else "local-mock"
        return arch

    @app.get("/api/metrics")
    async def get_metrics() -> dict[str, Any]:
        metrics = svc.state.get_metrics_summary()
        metrics["ws_clients"] = svc.ws_hub.client_count
        metrics["cloud_mode"] = "cloud" if svc.cloud.cloud_enabled else "local-mock"
        return metrics

    @app.get("/api/events")
    async def get_events(
        building_id: str | None = Query(default=None),
        event_type: str | None = Query(default=None),
        trace_id: str | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
    ) -> dict[str, Any]:
        return await svc.cloud.query_history(
            building_id=building_id,
            event_type=event_type,
            trace_id=trace_id,
            limit=limit,
        )

    @app.get("/api/events/{event_id}")
    async def get_event_by_id(event_id: str) -> dict[str, Any]:
        found = await svc.cloud.get_event(event_id)
        if found is None:
            raise HTTPException(status_code=404, detail="Event not found")
        return found

    @app.post("/api/predictions")
    async def post_prediction(req: PredictionRequest) -> dict[str, Any]:
        return await svc.cloud.predict_energy(req.building_id, req.features)

    @app.post("/api/actuators/command")
    async def send_actuator_command(req: ActuatorRequest) -> dict[str, Any]:
        if req.action not in ("on", "off"):
            raise HTTPException(status_code=400, detail="action must be 'on' or 'off'")
        cmd = ActuatorCommand(
            building_id=req.building_id,
            room_id=req.room_id,
            actuator_id=f"{req.room_id}-{req.actuator_type}",
            actuator_type=req.actuator_type,
            action=req.action,
            fog_id="control-plane",
            epoch=svc.coordinator.epoch,
        )
        topic = MqttTopics.actuator_command(req.building_id, req.room_id, req.actuator_type)
        published = svc.mqtt.publish_event(topic, cmd, qos=1) if svc.mqtt else False
        await svc.handle_event(cmd)
        return {"published_mqtt": published, "command": cmd.model_dump(mode="json")}

    @app.post("/api/rooms/environment")
    async def set_room_environment(req: EnvironmentRequest) -> dict[str, Any]:
        cmd = RoomControlCommand(
            building_id=req.building_id, room_id=req.room_id, control="environment",
            occupancy=req.occupancy, temperature=req.temperature, co2=req.co2,
        )
        topic = MqttTopics.room_control(req.building_id, req.room_id)
        published = svc.mqtt.publish_event(topic, cmd, qos=1) if svc.mqtt else False
        if not published:
            raise HTTPException(status_code=503, detail="Broker MQTT desconectado")
        await svc.handle_event(cmd)
        return {"published_mqtt": True, "command_id": cmd.event_id}

    @app.post("/api/rooms/sensor")
    async def set_room_sensor(req: SensorStateRequest) -> dict[str, Any]:
        cmd = RoomControlCommand(
            building_id=req.building_id, room_id=req.room_id, control="sensor",
            sensor_metric=req.metric, enabled=req.enabled,
        )
        topic = MqttTopics.room_control(req.building_id, req.room_id)
        published = svc.mqtt.publish_event(topic, cmd, qos=1) if svc.mqtt else False
        if not published:
            raise HTTPException(status_code=503, detail="Broker MQTT desconectado")
        await svc.handle_event(cmd)
        return {"published_mqtt": True, "command_id": cmd.event_id}

    @app.post("/api/system/simulation")
    async def set_simulation(req: SimulationRequest) -> dict[str, Any]:
        cmd = SystemControlCommand(paused=req.paused)
        published = svc.mqtt.publish_event(MqttTopics.EDGE_SYSTEM_CONTROL, cmd, qos=1) if svc.mqtt else False
        if not published:
            raise HTTPException(status_code=503, detail="Broker MQTT desconectado")
        await svc.handle_event(cmd)
        return {"published_mqtt": True, "command_id": cmd.event_id}

    @app.post("/api/system/mode")
    async def set_processing_mode(req: ModeRequest) -> dict[str, Any]:
        cmd = SystemControlCommand(paused=bool(svc.state.simulation_paused), mode=req.mode)
        published = svc.mqtt.publish_event(MqttTopics.EDGE_SYSTEM_CONTROL, cmd, qos=1) if svc.mqtt else False
        if not published:
            raise HTTPException(status_code=503, detail="Broker MQTT desconectado")
        await svc.handle_event(cmd)
        return {"published_mqtt": True, "command_id": cmd.event_id}

    @app.post("/api/fog/{fog_id}/failure")
    async def set_fog_failure(fog_id: Literal["fog-a", "fog-b", "fog-c"], req: ToggleRequest) -> dict[str, Any]:
        payload = {"action": "simulate_failure", "enabled": req.enabled}
        if not (svc.mqtt and svc.mqtt.publish_json(MqttTopics.fog_command(fog_id), payload, qos=1)):
            raise HTTPException(status_code=503, detail="Broker MQTT desconectado")
        return {"published_mqtt": True}

    @app.post("/api/system/cloud-link")
    async def set_cloud_link(req: ToggleRequest) -> dict[str, Any]:
        payload = {"action": "cloud_link", "enabled": req.enabled}
        sent = [
            bool(svc.mqtt and svc.mqtt.publish_json(MqttTopics.fog_command(fog_id), payload, qos=1))
            for fog_id in ("fog-a", "fog-b", "fog-c")
        ]
        if not all(sent):
            raise HTTPException(status_code=503, detail="Broker MQTT desconectado")
        return {"published_mqtt": True}

    @app.post("/api/rooms/mode")
    async def set_room_mode(req: RoomModeRequest) -> dict[str, Any]:
        cmd = RoomControlCommand(
            building_id=req.building_id, room_id=req.room_id,
            control="mode", manual=req.manual,
        )
        topic = MqttTopics.room_control(req.building_id, req.room_id)
        published = svc.mqtt.publish_event(topic, cmd, qos=1) if svc.mqtt else False
        if not published:
            raise HTTPException(status_code=503, detail="Broker MQTT desconectado")
        await svc.handle_event(cmd)
        return {"published_mqtt": True, "command_id": cmd.event_id}

    @app.websocket("/ws/events")
    async def ws_events(websocket: WebSocket) -> None:
        await svc.ws_hub.connect(websocket)
        try:
            await websocket.send_json(
                {
                    "type": "snapshot",
                    "campus": svc.state.get_campus_snapshot(),
                    "architecture": svc.coordinator.get_architecture_snapshot(),
                }
            )
            while True:
                # Keep socket alive and listen for optional client ping/text
                await websocket.receive_text()
        except WebSocketDisconnect:
            svc.ws_hub.disconnect(websocket)
        except Exception:
            svc.ws_hub.disconnect(websocket)

    return app


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    parser = argparse.ArgumentParser(description="CampusPulse Control Plane")
    parser.add_argument("--host", default=settings.control_plane_host)
    parser.add_argument("--port", type=int, default=settings.control_plane_port)
    parser.add_argument("--mqtt-host", default=settings.mqtt_host)
    parser.add_argument("--mqtt-port", type=int, default=settings.mqtt_port)
    parser.add_argument("--no-cloud", action="store_true", help="Force local-mock Cloud mode")
    args = parser.parse_args()

    service = ControlPlaneService(
        mqtt_host=args.mqtt_host,
        mqtt_port=args.mqtt_port,
        api_gateway_url="" if args.no_cloud else settings.api_gateway_url,
    )
    app = create_app(service)
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
