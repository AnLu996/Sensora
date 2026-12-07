from __future__ import annotations

import json
import logging
import threading
import time
from typing import Callable

import paho.mqtt.client as mqtt
from pydantic import ValidationError

from shared.schemas.events import BaseEvent, parse_event
from shared.schemas.mqtt_topics import MqttTopics

logger = logging.getLogger(__name__)

_BACKOFF_BASE = 1.0
_BACKOFF_MAX = 30.0


class ControlPlaneMqttBridge:
    """Subscribes to Edge/Fog MQTT topics and publishes coordinator commands."""

    def __init__(
        self,
        host: str = "localhost",
        port: int = 18830,
        keepalive: int = 60,
        client_id: str = "campuspulse-control-plane",
        on_event: Callable[[BaseEvent], None] | None = None,
    ) -> None:
        self._host = host
        self._port = port
        self._keepalive = keepalive
        self._client_id = client_id
        self._on_event = on_event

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
        self._client.connect_async(self._host, self._port, self._keepalive)
        self._client.loop_start()

    def disconnect(self) -> None:
        self._stopping = True
        self._client.loop_stop()
        try:
            self._client.disconnect()
        except Exception:
            pass

    def publish_json(self, topic: str, payload: dict, qos: int = 1) -> bool:
        if not self._connected:
            logger.debug("MQTT not connected — skipping publish on %s", topic)
            return False
        result = self._client.publish(topic, json.dumps(payload), qos=qos)
        return result.rc == mqtt.MQTT_ERR_SUCCESS

    def publish_event(self, topic: str, event: BaseEvent, qos: int = 1) -> bool:
        if not self._connected:
            logger.debug("MQTT not connected — skipping publish on %s", topic)
            return False
        result = self._client.publish(topic, event.to_json(), qos=qos)
        return result.rc == mqtt.MQTT_ERR_SUCCESS

    def handle_raw_message(self, topic: str, payload: str | bytes) -> BaseEvent | None:
        """Validate incoming MQTT payload into a typed BaseEvent and dispatch."""
        try:
            event = parse_event(payload)
        except (ValidationError, ValueError, KeyError, json.JSONDecodeError) as exc:
            logger.debug("Ignoring unparsed MQTT message on %s: %s", topic, exc)
            return None

        if self._on_event is not None:
            self._on_event(event)
        return event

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

    def _on_connect(self, client, userdata, flags, reason_code, properties) -> None:
        if reason_code == 0:
            with self._lock:
                self._connected = True
                self._backoff = _BACKOFF_BASE
            client.subscribe("campus/building/#", qos=1)
            client.subscribe(MqttTopics.EDGE_SYSTEM_ACK, qos=1)
            client.subscribe("campus/fog/+/heartbeat", qos=1)
            logger.info("Control Plane connected to MQTT at %s:%d", self._host, self._port)
        else:
            logger.error("Control Plane MQTT connect failed: %s", reason_code)

    def _on_disconnect(self, client, userdata, disconnect_flags, reason_code, properties) -> None:
        with self._lock:
            self._connected = False
        if not self._stopping:
            logger.warning("Control Plane MQTT disconnected (rc=%s)", reason_code)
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
            try:
                self._client.connect_async(self._host, self._port, self._keepalive)
            except Exception as exc:
                logger.error("Control Plane MQTT reconnect failed: %s", exc)
                self._schedule_reconnect()

        threading.Thread(target=_attempt, daemon=True).start()
