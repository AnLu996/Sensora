import asyncio
import json

import httpx

from fog.cloud_only import CloudOnlyRelay
from shared.schemas.events import Mode, SensorReading


def test_relay_sends_reading_and_publishes_changed_decisions_only():
    paths, commands = [], []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        if request.url.path == "/v1/decisions":
            assert json.loads(request.content)["metric"] == "temperature"
            return httpx.Response(200, json={"decisions": [{"actuator": "ac", "action": "on"}]})
        return httpx.Response(202, json={})

    async def run():
        relay = CloudOnlyRelay("fog-a", "http://cloud.test", commands.append,
                               client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
        reading = SensorReading(building_id="A", room_id="A101", sensor_id="A101-temperature",
                                metric="temperature", value=30, unit="C", fog_id="fog-a",
                                mode=Mode.CLOUD_ONLY)
        await relay.relay(reading)
        await relay.relay(reading)
        await relay.close()

    asyncio.run(run())
    assert sorted(paths) == ["/v1/decisions"] * 2 + ["/v1/events"] * 2
    assert [(c.actuator_type, c.action, c.mode) for c in commands] == [("ac", "on", Mode.CLOUD_ONLY)]
