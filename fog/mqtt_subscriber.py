from __future__ import annotations

import json
import logging
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Callable

import paho.mqtt.client as mqtt
from pydantic import ValidationError

from shared.schemas.events import BaseEvent, SensorReading
from shared.schemas.mqtt_topics import MqttTopics

logger = logging.getLogger(__name__)

_BACKOFF_BASE = 1.0
_BACKOFF_MAX = 30.0


class DeduplicationCache:
    """Bounded FIFO cache of seen event_ids to drop duplicate QoS-1 deliveries."""

    def __init__(self, max_size: int = 10_000) -> None:
        if max_size <= 0:
            raise ValueError("max_size must be positive")
        self.max_size = max_size
        self._seen: OrderedDict[str, None] = OrderedDict()

    def seen_or_add(self, event_id: str) -> bool:
        """Return True if already seen; otherwise record and return False."""
        if event_id in self._seen:
            return True
        self._seen[event_id] = None
        if len(self._seen) > self.max_size:
            self._seen.popitem(last=False)
        return False

    def __len__(self) -> int:
        return len(self._seen)


@dataclass
class SubscriberStats:
    received: int = 0
    accepted: int = 0
    duplicates: int = 0
    invalid: int = 0


class MqttSubscriber:
    """MQTT subscriber/publisher for a Fog node with Pydantic validation and dedup."""

    def __init__(
        self,
        fog_id: str,
        buildings: list[str] | None = None,
        host: str = "localhost",
        port: int = 18830,
        alt_host: str | None = None,
        alt_port: int | None = None,
        keepalive: int = 60,
        on_reading: Callable[[SensorReading], None] | None = None,
        on_fog_command: Callable[[dict], None] | None = None,
        dedup_size: int = 10_000,
    ) -> None:
        self.fog_id = fog_id
        self.buildings = list(buildings or ["A"])
        self._primary = (host, port)
        self._alt = (alt_host or host, alt_port or port)
        self._keepalive = keepalive
        self._on_reading = on_reading
        self._on_fog_command = on_fog_command
        self.dedup = DeduplicationCache(max_size=dedup_size)
        self.stats = SubscriberStats()

        self._using_alt = False
        self._connected = False
        self._stopping = False
        self._lock = threading.Lock()
        self._backoff = _BACKOFF_BASE
        self._client = self._build_client()

    @property
    def is_connected(self) -> bool:
        return self._connected

    def connect(self) -> None:
        self._stopping = False
        host, port = self._primary
        self._client.connect_async(host, port, self._keepalive)
        self._client.loop_start()

    def disconnect(self) -> None:
        self._stopping = True
        self._client.loop_stop()
        try:
            self._client.disconnect()
        except Exception:
            pass

    def subscribe_building(self, building_id: str) -> None:
        if building_id not in self.buildings:
            self.buildings.append(building_id)
        if self._connected:
            self._client.subscribe(MqttTopics.building_subscribe(building_id), qos=1)

    def unsubscribe_building(self, building_id: str) -> None:
        if building_id in self.buildings:
            self.buildings.remove(building_id)
        if self._connected:
            self._client.unsubscribe(MqttTopics.building_subscribe(building_id))

    def publish_event(self, topic: str, event: BaseEvent, qos: int = 1) -> bool:
        if not self._connected:
            logger.debug("MQTT not connected — skipping publish on %s", topic)
            return False
        result = self._client.publish(topic, event.to_json(), qos=qos)
        return result.rc == mqtt.MQTT_ERR_SUCCESS

    def handle_raw_message(self, topic: str, payload: str | bytes) -> SensorReading | None:
        """Validate, deduplicate, and route an incoming MQTT message."""
        if topic == MqttTopics.fog_command(self.fog_id):
            self._handle_command_message(payload)
            return None

        # Only process sensor reading topics: campus/building/{b}/room/{r}/sensor/{m}
        if "/sensor/" not in topic:
            return None

        self.stats.received += 1
        try:
            reading = SensorReading.model_validate_json(payload)
        except (ValidationError, ValueError) as exc:
            self.stats.invalid += 1
            logger.warning("Invalid SensorReading on %s: %s", topic, exc)
            return None

        if self.dedup.seen_or_add(reading.event_id):
            self.stats.duplicates += 1
            return None

        self.stats.accepted += 1
        if self._on_reading is not None:
            self._on_reading(reading)
        return reading

    def _handle_command_message(self, payload: str | bytes) -> None:
        try:
            data = json.loads(payload)
        except (json.JSONDecodeError, TypeError) as exc:
            logger.warning("Invalid fog command JSON: %s", exc)
            return
        if self._on_fog_command is not None:
            self._on_fog_command(data)

    # ── Paho callbacks ────────────────────────────────────────────────────────

    def _build_client(self) -> mqtt.Client:
        client = mqtt.Client(
            client_id=f"campuspulse-{self.fog_id}",
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        )
        client.on_connect = self._on_connect
        client.on_disconnect = self._on_disconnect
        client.on_message = self._on_message
        return client

    def _on_connect(self, client, userdata, flags, reason_code, properties) -> None:
        if reason_code == 0:
            with self._lock:
                self._connected = True
                self._backoff = _BACKOFF_BASE
            for building_id in self.buildings:
                client.subscribe(MqttTopics.building_subscribe(building_id), qos=1)
            client.subscribe(MqttTopics.fog_command(self.fog_id), qos=1)
            logger.info("Fog %s connected to MQTT (buildings=%s)", self.fog_id, self.buildings)
        else:
            logger.error("Fog %s MQTT connect failed: %s", self.fog_id, reason_code)

    def _on_disconnect(self, client, userdata, disconnect_flags, reason_code, properties) -> None:
        with self._lock:
            self._connected = False
        if not self._stopping:
            logger.warning("Fog %s MQTT disconnected (rc=%s)", self.fog_id, reason_code)
            self._schedule_reconnect()

    def _on_message(self, client, userdata, msg) -> None:
        self.handle_raw_message(msg.topic, msg.payload)

    def _schedule_reconnect(self) -> None:
        delay = self._backoff
        self._backoff = min(self._backoff * 2, _BACKOFF_MAX)

        def _attempt() -> None:
            time.sleep(delay)
            if self._stopping:
                return
            with self._lock:
                self._using_alt = not self._using_alt
                host, port = self._alt if self._using_alt else self._primary
            try:
                self._client.connect_async(host, port, self._keepalive)
            except Exception as exc:
                logger.error("Fog %s reconnect failed: %s", self.fog_id, exc)
                self._schedule_reconnect()

        threading.Thread(target=_attempt, daemon=True).start()
