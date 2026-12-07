from __future__ import annotations

import argparse
import asyncio
import logging
import os
import time
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI

from fog.aggregator import WindowAggregator
from fog.cloud_only import CloudOnlyRelay
from fog.forwarder import CloudForwarder, FlushResult
from fog.heartbeat import HeartbeatManager
from fog.mqtt_subscriber import MqttSubscriber
from fog.outbox import SqliteOutbox
from fog.rules_engine import RuleConfig, RulesEngine
from shared.config import settings
from shared.schemas.events import ActuatorCommand, AnomalyDetected, BaseEvent, Mode, SensorReading
from shared.schemas.mqtt_topics import MqttTopics

logger = logging.getLogger(__name__)


class FogNode:
    """Coordinates MQTT ingestion, local rules, aggregation, outbox, and forwarding."""

    def __init__(
        self,
        fog_id: str | None = None,
        building_id: str | None = None,
        mqtt_host: str | None = None,
        mqtt_port: int | None = None,
        api_gateway_url: str | None = None,
        aggregation_window: int | None = None,
        heartbeat_interval: float | None = None,
        outbox_path: str = "fog_outbox.db",
        enable_mqtt: bool = True,
        verbose: bool = False,
        rule_config: RuleConfig | None = None,
    ) -> None:
        self.fog_id = fog_id or settings.fog_id
        self.building_id = building_id or settings.fog_building_id
        self.buildings = [b.strip() for b in self.building_id.split(",") if b.strip()]
        self.verbose = verbose

        self.rules = RulesEngine(fog_id=self.fog_id, config=rule_config)
        self.aggregator = WindowAggregator(
            fog_id=self.fog_id,
            window_seconds=aggregation_window or settings.fog_aggregation_window,
        )
        self.heartbeat = HeartbeatManager(
            fog_id=self.fog_id,
            building_id=self.building_id,
            interval_seconds=heartbeat_interval or settings.fog_heartbeat_interval,
        )
        self.outbox = SqliteOutbox(db_path=outbox_path)
        self.forwarder = CloudForwarder(
            outbox=self.outbox,
            api_gateway_url=(
                settings.api_gateway_url if api_gateway_url is None else api_gateway_url
            ),
            aws_region=settings.aws_region,
        )

        self.cloud_only = CloudOnlyRelay(
            fog_id=self.fog_id,
            api_gateway_url=self.forwarder.api_gateway_url,
            publish_command=self._publish_command,
        )

        self._loop: asyncio.AbstractEventLoop | None = None
        self._queue: asyncio.Queue[SensorReading] = asyncio.Queue()
        self.subscriber: MqttSubscriber | None = None

        if enable_mqtt:
            self.subscriber = MqttSubscriber(
                fog_id=self.fog_id,
                buildings=self.buildings,
                host=mqtt_host or settings.mqtt_host,
                port=mqtt_port or settings.mqtt_port,
                alt_host=settings.mqtt_alt_host,
                alt_port=settings.mqtt_alt_port,
                keepalive=settings.mqtt_keepalive,
                on_reading=self._enqueue_from_mqtt,
                on_fog_command=self._handle_fog_command,
            )
        self._release_requests: list[str] = []

        self.readings_processed = 0
        self.commands_emitted = 0
        self.aggregates_emitted = 0
        self.anomalies_emitted = 0
        self.failed = False

    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        await self.outbox.init()
        if self.subscriber is not None:
            self.subscriber.connect()

    async def stop(self) -> None:
        if self.subscriber is not None:
            self.subscriber.disconnect()
        # Flush remaining window into outbox before closing
        for agg in self.aggregator.flush_all():
            await self.outbox.enqueue(agg)
            self.aggregates_emitted += 1
        await self.cloud_only.close()
        await self.forwarder.close()
        await self.outbox.close()

    def _enqueue_from_mqtt(self, reading: SensorReading) -> None:
        if self._loop is not None and not self._loop.is_closed():
            self._loop.call_soon_threadsafe(self._queue.put_nowait, reading)

    def _handle_fog_command(self, payload: dict) -> None:
        # Fallos simulados desde el dashboard para demostrar la resiliencia.
        if payload.get("action") == "simulate_failure":
            self.failed = bool(payload.get("enabled"))
            self.rules.forget_sensors()
            logger.warning("Fog %s failure simulation: %s", self.fog_id, self.failed)
            return
        if payload.get("action") == "cloud_link":
            up = bool(payload.get("enabled"))
            self.forwarder.link_up = self.cloud_only.link_up = up
            logger.warning("Fog %s cloud link up: %s", self.fog_id, up)
            return
        if payload.get("action") == "release_building":
            target = str(payload.get("building_id", "")).strip()
            self.heartbeat.release(target)
            if self.subscriber is not None:
                self.subscriber.unsubscribe_building(target)
            self.rules.forget_sensors(target)
            logger.info("Fog %s released building %s", self.fog_id, target)
            return
        if payload.get("action") == "assign_building":
            target = str(payload.get("building_id", "")).strip()
            new_epoch = int(payload.get("epoch", self.heartbeat.epoch + 1))
            if target:
                self.heartbeat.apply_failover(target, new_epoch)
                self.rules.set_epoch(self.heartbeat.epoch)
                if self.subscriber is not None:
                    self.subscriber.subscribe_building(target)
                logger.info(
                    "Fog %s took over building %s (epoch=%d)",
                    self.fog_id,
                    target,
                    self.heartbeat.epoch,
                )

    async def process_reading(
        self,
        reading: SensorReading,
        now: float | None = None,
    ) -> list[BaseEvent]:
        """Process one reading through rules + aggregator and persist cloud events."""
        if self.failed:
            return []
        self.readings_processed += 1
        if reading.mode == Mode.CLOUD_ONLY and self.cloud_only.enabled:
            self.cloud_only.submit(reading)
            return []
        self.aggregator.add(reading, now=now)
        emitted = self.rules.evaluate(reading, now=now)

        for event in emitted:
            if isinstance(event, ActuatorCommand):
                self.commands_emitted += 1
                self._publish_command(event)
            else:
                self.anomalies_emitted += 1
                self._publish_anomaly(event)
            await self.outbox.enqueue(event)
            if self.verbose:
                logger.info("Rule event [%s]: %s", event.event_type.value, event.to_json())

        return emitted

    async def tick(self, now: float | None = None, flush: bool = True) -> dict[str, int]:
        """Run periodic timeout checks, window flushes, heartbeat, and cloud forwarder."""
        drained = 0
        while not self._queue.empty():
            reading = self._queue.get_nowait()
            await self.process_reading(reading, now=now)
            drained += 1
        if self.failed:  # un nodo caído no decide, no agrega ni envía latidos
            return {"drained": drained, "timeouts": 0, "aggregates": 0, "forwarded": 0, "failed": 0}

        timeouts = self.rules.check_timeouts(now=now)
        for anomaly in timeouts:
            self.anomalies_emitted += 1
            self._publish_anomaly(anomaly)
            await self.outbox.enqueue(anomaly)

        aggregates = self.aggregator.flush_if_ready(now=now)
        for agg in aggregates:
            self.aggregates_emitted += 1
            await self.outbox.enqueue(agg)
            if self.verbose:
                logger.info("Aggregate emitted: %s", agg.to_json())

        hb = self.heartbeat.maybe_emit(
            active_sensors=self.rules.active_sensor_count(now=now),
            now=now,
        )
        if hb is not None and self.subscriber is not None:
            self.subscriber.publish_event(MqttTopics.fog_heartbeat(self.fog_id), hb, qos=1)

        flush_res = await self.forwarder.flush_once(now=now) if flush else FlushResult()
        return {
            "drained": drained,
            "timeouts": len(timeouts),
            "aggregates": len(aggregates),
            "forwarded": flush_res.sent,
            "failed": flush_res.failed,
        }

    def _publish_command(self, cmd: ActuatorCommand) -> None:
        if self.subscriber is None:
            return
        topic = MqttTopics.actuator_command(cmd.building_id, cmd.room_id, cmd.actuator_type)
        self.subscriber.publish_event(topic, cmd, qos=1)

    def _publish_anomaly(self, anomaly: AnomalyDetected) -> None:
        """Publica la alerta en la red local para que el dashboard la vea sin pasar por la nube."""
        if self.subscriber is None:
            return
        topic = MqttTopics.anomaly(anomaly.building_id, anomaly.room_id)
        self.subscriber.publish_event(topic, anomaly, qos=1)

    async def get_status(self) -> dict:
        return {
            "fog_id": self.fog_id,
            "failure_simulated": self.failed,
            "cloud_link_up": self.forwarder.link_up,
            "buildings": self.heartbeat.buildings,
            "epoch": self.heartbeat.epoch,
            "mqtt_connected": self.subscriber.is_connected if self.subscriber else False,
            "active_sensors": self.rules.active_sensor_count(),
            "readings_processed": self.readings_processed,
            "commands_emitted": self.commands_emitted,
            "aggregates_emitted": self.aggregates_emitted,
            "anomalies_emitted": self.anomalies_emitted,
            "outbox_pending": await self.outbox.pending_count(),
            "cloud_requests": self.forwarder.requests + self.cloud_only.requests,
            "cloud_bytes": self.forwarder.bytes_sent + self.cloud_only.bytes_sent,
        }


def create_app(node: FogNode) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await node.start()
        stop_event = asyncio.Event()

        async def _loop() -> None:
            while not stop_event.is_set():
                try:
                    await node.tick(flush=False)
                except Exception as exc:
                    logger.exception("Fog tick error: %s", exc)
                await asyncio.sleep(0.02)

        # El envío a la nube va aparte: si AWS tarda o cae, las reglas locales siguen.
        async def _forward() -> None:
            while not stop_event.is_set():
                try:
                    if not node.failed:
                        await node.forwarder.flush_once()
                except Exception as exc:
                    logger.exception("Fog forwarder error: %s", exc)
                await asyncio.sleep(0.25)

        task = asyncio.gather(_loop(), _forward())
        try:
            yield
        finally:
            stop_event.set()
            await task
            await node.stop()

    app = FastAPI(title=f"CampusPulse Fog ({node.fog_id})", lifespan=lifespan)

    @app.get("/health")
    async def health() -> dict:
        return {"status": "ok", "fog_id": node.fog_id}

    @app.get("/metrics")
    async def metrics() -> dict:
        return await node.get_status()

    return app


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    parser = argparse.ArgumentParser(description="CampusPulse Fog Node")
    parser.add_argument("--fog-id", default=settings.fog_id)
    parser.add_argument("--building", default=settings.fog_building_id)
    parser.add_argument("--mqtt-host", default=settings.mqtt_host)
    parser.add_argument("--mqtt-port", type=int, default=settings.mqtt_port)
    parser.add_argument("--window", type=int, default=settings.fog_aggregation_window)
    parser.add_argument("--outbox", default=os.environ.get("FOG_OUTBOX_PATH", "fog_outbox.db"))
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--no-cloud", action="store_true", help="Buffer events in SQLite only")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    node = FogNode(
        fog_id=args.fog_id,
        building_id=args.building,
        mqtt_host=args.mqtt_host,
        mqtt_port=args.mqtt_port,
        api_gateway_url="" if args.no_cloud else settings.api_gateway_url,
        aggregation_window=args.window,
        outbox_path=args.outbox,
        verbose=args.verbose,
    )
    app = create_app(node)
    uvicorn.run(app, host="0.0.0.0", port=args.port, log_level="info")


if __name__ == "__main__":
    main()
