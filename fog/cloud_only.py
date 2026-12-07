"""Modo Cloud-only: el Fog solo reenvía y AWS decide.

No hay reglas locales, agregación ni outbox. Cada lectura viaja a la nube y la
decisión de POST /v1/decisions vuelve como comando MQTT.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Callable

import httpx

from shared.api_auth import api_key_headers
from shared.schemas.events import ActuatorCommand, Mode, SensorReading

logger = logging.getLogger(__name__)


class CloudOnlyRelay:
    def __init__(
        self,
        fog_id: str,
        api_gateway_url: str,
        publish_command: Callable[[ActuatorCommand], None],
        client: httpx.AsyncClient | None = None,
        max_in_flight: int = 20,
    ) -> None:
        self.fog_id = fog_id
        self.url = api_gateway_url.rstrip("/")
        self.publish_command = publish_command
        self.client = client or httpx.AsyncClient(timeout=5.0)
        self._slots = asyncio.Semaphore(max_in_flight)
        self._tasks: set[asyncio.Task] = set()
        self._occupancy: dict[str, float] = {}
        self._commanded: dict[tuple[str, str], str] = {}
        self.requests = 0
        self.bytes_sent = 0
        self.failures = 0
        self.link_up = True

    @property
    def enabled(self) -> bool:
        return bool(self.url)

    def submit(self, reading: SensorReading) -> None:
        if not self.link_up:  # sin Fog que decida ni buffer, la lectura se pierde
            self.failures += 1
            return
        task = asyncio.create_task(self.relay(reading))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def relay(self, reading: SensorReading) -> None:
        await asyncio.gather(self._decide(reading), self._post("/v1/events", reading.to_json()))

    async def _post(self, path: str, body: str) -> httpx.Response | None:
        async with self._slots:
            self.requests += 1
            self.bytes_sent += len(body.encode())
            try:
                response = await self.client.post(
                    self.url + path, content=body, headers={"Content-Type": "application/json", **api_key_headers()}
                )
                response.raise_for_status()
                return response
            except httpx.HTTPError as exc:
                self.failures += 1
                logger.warning("Cloud-only request failed: %s", exc)
                return None

    async def _decide(self, reading: SensorReading) -> None:
        if reading.metric == "occupancy":
            self._occupancy[reading.room_id] = reading.value
            return
        payload = {
            "building_id": reading.building_id,
            "room_id": reading.room_id,
            "trace_id": reading.trace_id,
            "metric": reading.metric,
            "value": reading.value,
        }
        if reading.metric == "energy" and reading.room_id in self._occupancy:
            payload["occupancy"] = self._occupancy[reading.room_id]
        response = await self._post("/v1/decisions", httpx.Request("POST", self.url, json=payload).content.decode())
        if response is None:
            return
        for decision in response.json().get("decisions", []):
            actuator, action = decision.get("actuator"), decision.get("action")
            # La Lambda no guarda estado: solo se publica si la orden cambia.
            if not actuator or self._commanded.get((reading.room_id, actuator)) == action:
                continue
            self._commanded[(reading.room_id, actuator)] = action
            self.publish_command(ActuatorCommand(
                trace_id=reading.trace_id,
                mode=Mode.CLOUD_ONLY,
                building_id=reading.building_id,
                room_id=reading.room_id,
                actuator_id=f"{reading.room_id}-{actuator}",
                actuator_type=actuator,
                action=action,
                fog_id=self.fog_id,
            ))

    async def close(self) -> None:
        if self._tasks:
            await asyncio.wait(self._tasks, timeout=5)
        await self.client.aclose()
