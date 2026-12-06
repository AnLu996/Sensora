from __future__ import annotations

import json
import logging
import threading
import time
from typing import Callable

import paho.mqtt.client as mqtt
from shared.schemas.mqtt_topics import MqttTopics

logger = logging.getLogger(__name__)

_BACKOFF_BASE = 1.0
_BACKOFF_MAX = 30.0


class MqttPublisher:
    """Thread-safe MQTT publisher with exponential-backoff reconnection and
    automatic failover to an alternative broker."""

    def __init__(
        self,
        host: str = "localhost",
        port: int = 18830,
        alt_host: str | None = None,
        alt_port: int | None = None,
        keepalive: int = 60,
        client_id: str = "campuspulse-edge",
        on_command: Callable[[str, dict], None] | None = None,
    ) -> None:
        self._primary = (host, port)
        self._alt = (alt_host or host, alt_port or port)
        self._keepalive = keepalive
        self._client_id = client_id
        self._on_command = on_command

        self._using_alt = False
        self._connected = False
        self._lock = threading.Lock()
        self._backoff = _BACKOFF_BASE

        self._client = self._build_client()

    # ── Public API ────────────────────────────────────────────────────────────

    def connect(self) -> None:
        host, port = self._primary
        self._client.connect_async(host, port, self._keepalive)
        self._client.loop_start()

    def disconnect(self) -> None:
        self._client.loop_stop()
        self._client.disconnect()

    def publish(self, topic: str, payload: dict, qos: int = 1) -> bool:
        if not self._connected:
            logger.warning("MQTT not connected — dropping message on %s", topic)
            return False
        result = self._client.publish(topic, json.dumps(payload), qos=qos)
        return result.rc == mqtt.MQTT_ERR_SUCCESS

    @property
    def is_connected(self) -> bool:
        return self._connected

    # ── Paho callbacks ────────────────────────────────────────────────────────

    def _build_client(self) -> mqtt.Client:
        client = mqtt.Client(
            client_id=self._client_id,
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        )
        client.on_connect = self._on_connect
        client.on_disconnect = self._on_disconnect
        client.on_message = self._on_message
        return client

    def _on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code == 0:
            with self._lock:
                self._connected = True
                self._backoff = _BACKOFF_BASE
                broker = "alt" if self._using_alt else "primary"
            logger.info("Connected to MQTT broker (%s)", broker)
            # Subscribe to actuator commands and fog commands
            client.subscribe("campus/building/+/room/+/actuator/+", qos=1)
            client.subscribe("campus/building/+/room/+/control", qos=1)
            client.subscribe(MqttTopics.EDGE_SYSTEM_CONTROL, qos=1)
            client.subscribe("campus/fog/+/command", qos=1)
        else:
            logger.error("MQTT connect failed: %s", reason_code)

    def _on_disconnect(self, client, userdata, disconnect_flags, reason_code, properties):
        with self._lock:
            self._connected = False
        logger.warning("MQTT disconnected (rc=%s) — will reconnect", reason_code)
        self._schedule_reconnect()

    def _on_message(self, client, userdata, msg):
        if self._on_command is None:
            return
        try:
            payload = json.loads(msg.payload)
            self._on_command(msg.topic, payload)
        except Exception as exc:
            logger.error("Error processing command on %s: %s", msg.topic, exc)

    # ── Reconnection with failover ────────────────────────────────────────────

    def _schedule_reconnect(self) -> None:
        delay = self._backoff
        self._backoff = min(self._backoff * 2, _BACKOFF_MAX)

        def _attempt():
            time.sleep(delay)
            with self._lock:
                # Try alternate broker after first failure
                if not self._using_alt:
                    self._using_alt = True
                    host, port = self._alt
                else:
                    self._using_alt = False
                    host, port = self._primary

            logger.info("Reconnecting to %s:%d …", host, port)
            try:
                self._client.reconnect()
            except Exception:
                try:
                    self._client.connect_async(host, port, self._keepalive)
                except Exception as exc:
                    logger.error("Reconnect failed: %s", exc)
                    self._schedule_reconnect()

        threading.Thread(target=_attempt, daemon=True).start()
