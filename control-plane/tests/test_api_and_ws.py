import asyncio

import httpx
import pytest
from cloud_client import CloudProxyClient
from fastapi.testclient import TestClient
from main import ControlPlaneService, create_app
from mqtt_bridge import ControlPlaneMqttBridge
from state import CampusStateStore

from shared.schemas.events import FogHeartbeat, SensorReading


def test_control_plane_rest_and_websocket_live_broadcast():
    svc = ControlPlaneService(api_gateway_url="", enable_mqtt=False)
    app = create_app(svc)

    with TestClient(app) as client:
        assert client.get("/api/health").json() == {
            "status": "ok",
            "mqtt_connected": False,
            "cloud_mode": "local-mock",
            "ws_clients": 0,
        }

        with client.websocket_connect("/ws/events") as ws:
            snapshot = ws.receive_json()
            assert snapshot["type"] == "snapshot"
            assert snapshot["campus"]["building_count"] == 0

            # Simulate incoming reading + heartbeat
            reading = SensorReading(
                building_id="A",
                room_id="A101",
                sensor_id="A101-temperature",
                metric="temperature",
                value=24.5,
                unit="C",
                fog_id="fog-a",
            )
            hb = FogHeartbeat(fog_id="fog-a", building_id="A", active_sensors=1, epoch=0)

            asyncio.run(svc.handle_event(reading, now=1.0))
            msg1 = ws.receive_json()
            assert msg1["type"] == "event"
            assert msg1["event"]["event_id"] == reading.event_id

            asyncio.run(svc.handle_event(hb, now=1.0))
            msg2 = ws.receive_json()
            assert msg2["type"] == "event"
            assert msg2["event"]["event_type"] == "fog_heartbeat"

        # REST endpoints reflect live state and local-mock Cloud fallback
        campus = client.get("/api/campus").json()
        assert campus["building_count"] == 1
        assert campus["buildings"][0]["avg_temperature"] == 24.5

        arch = client.get("/api/architecture").json()
        assert arch["cloud_mode"] == "local-mock"
        nodes = {n["fog_id"]: n for n in arch["nodes"]}
        assert nodes["fog-a"]["status"] == "online"

        events_resp = client.get("/api/events?building_id=A").json()
        assert events_resp["source"] == "local-mock"
        assert len(events_resp["items"]) == 2

        pred = client.post("/api/predictions", json={"building_id": "A"}).json()
        assert pred["source"] == "local-mock"
        assert pred["model_version"] == "local-baseline-v0"

        cmd_resp = client.post(
            "/api/actuators/command",
            json={
                "building_id": "A",
                "room_id": "A101",
                "actuator_type": "ac",
                "action": "on",
            },
        )
        assert cmd_resp.status_code == 200
        assert cmd_resp.json()["command"]["action"] == "on"


def test_mqtt_bridge_parses_events_and_ignores_invalid():
    seen = []
    bridge = ControlPlaneMqttBridge(on_event=seen.append)

    reading = SensorReading(
        building_id="B",
        room_id="B102",
        sensor_id="B102-co2",
        metric="co2",
        value=720.0,
        unit="ppm",
        fog_id="fog-b",
    )
    assert bridge.handle_raw_message("campus/building/B/room/B102/sensor/co2", reading.to_json()) is not None
    assert bridge.handle_raw_message("campus/building/B/room/B102/sensor/co2", "{bad") is None
    assert len(seen) == 1


@pytest.mark.asyncio
async def test_cloud_proxy_uses_cloud_when_available_and_falls_back_on_error():
    store = CampusStateStore()
    local_ev = SensorReading(
        building_id="A",
        room_id="A101",
        sensor_id="A101-co2",
        metric="co2",
        value=550.0,
        unit="ppm",
        fog_id="fog-a",
    )
    store.apply_event(local_ev)

    def ok_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/history":
            return httpx.Response(200, json=[{"event_id": "cloud-1", "event_type": "sensor_aggregate"}])
        return httpx.Response(500, json={"error": "boom"})

    client_ok = httpx.AsyncClient(transport=httpx.MockTransport(ok_handler))
    proxy = CloudProxyClient(
        state_store=store,
        api_gateway_url="http://mock-cloud.local",
        sign_requests=False,
        client=client_ok,
    )
    res = await proxy.query_history()
    assert res["source"] == "cloud"
    assert res["items"][0]["event_id"] == "cloud-1"

    # Predict fails with 500 -> gracefully falls back to local-mock
    pred = await proxy.predict_energy("A")
    assert pred["source"] == "local-mock"

    await client_ok.aclose()
    await proxy.close()
