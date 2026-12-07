import asyncio
import json

import httpx
import pytest
from cloud_client import CloudProxyClient
from fastapi.testclient import TestClient
from main import ControlPlaneService, create_app
from mqtt_bridge import ControlPlaneMqttBridge
from state import CampusStateStore

from shared.schemas.events import FogHeartbeat, SensorReading, RoomControlAck, SystemControlAck


def test_control_plane_rest_and_websocket_live_broadcast():
    """Verifica `/api/health` (incluyendo `cloud_verified`), WebSocket `/ws/events` en vivo y los endpoints REST del Control Plane."""
    svc = ControlPlaneService(api_gateway_url="", enable_mqtt=False)
    app = create_app(svc)

    with TestClient(app) as client:
        assert client.get("/api/health").json() == {
            "status": "ok",
            "mqtt_connected": False,
            "cloud_mode": "local-mock",
            "cloud_verified": False,
            "ws_clients": 0,
            "processing_mode": "fog-cloud",
            "simulation_paused": None,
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
        assert campus["buildings"][0]["rooms"][0]["last_reading_at"] == reading.timestamp.isoformat().replace('+00:00', 'Z')
        assert campus["buildings"][0]["rooms"][0]["metric_updated_at"]["temperature"] == campus["buildings"][0]["rooms"][0]["last_reading_at"]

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
    """Verifica que el puente MQTT parsea eventos válidos con Pydantic y descarta JSON corrupto sin caerse."""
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


def test_room_control_api_validates_and_requires_broker():
    """Comprueba que las rutas de control de aula devuelven 503 sin broker MQTT y 422 ante valores fuera de rango."""
    svc = ControlPlaneService(api_gateway_url="", enable_mqtt=False)
    with TestClient(create_app(svc)) as client:
        payload = {"building_id": "A", "room_id": "A101", "occupancy": 28, "temperature": 25, "co2": 800}
        assert client.post("/api/rooms/environment", json=payload).status_code == 503
        assert client.post("/api/rooms/environment", json={**payload, "occupancy": 41}).status_code == 422
        assert client.post("/api/rooms/sensor", json={"building_id": "A", "room_id": "A101", "metric": "co2", "enabled": False}).status_code == 503


def test_room_control_api_publishes_typed_command():
    """Verifica que modificar ambiente o modo manual publica el comando tipado en MQTT y actualiza el estado solo al recibir ACK."""
    class FakeMqtt:
        is_connected = True
        published = []

        def connect(self):
            pass

        def disconnect(self):
            pass

        def publish_event(self, topic, event, qos=1):
            self.published.append((topic, event, qos))
            return True

    svc = ControlPlaneService(api_gateway_url="", enable_mqtt=False)
    fake = FakeMqtt()
    svc.mqtt = fake
    with TestClient(create_app(svc)) as client:
        response = client.post("/api/rooms/environment", json={
            "building_id": "A", "room_id": "A101", "occupancy": 24,
            "temperature": 26, "co2": 900,
        })
        assert response.status_code == 200
        topic, cmd, qos = fake.published[0]
        assert topic == "campus/building/A/room/A101/control"
        assert cmd.event_id == response.json()["command_id"]
        assert (cmd.occupancy, cmd.temperature, cmd.co2, qos) == (24, 26, 900, 1)
        assert client.get("/api/campus").json()["buildings"][0]["rooms"][0]["metrics"] == {}

        mode_response = client.post("/api/rooms/mode", json={"building_id": "A", "room_id": "A101", "manual": True})
        assert mode_response.status_code == 200
        assert fake.published[-1][1].control == "mode"
        assert client.get("/api/campus").json()["buildings"][0]["rooms"][0]["manual_control"] is False
        svc.state.apply_event(RoomControlAck(command_id=mode_response.json()["command_id"], building_id="A", room_id="A101", control="mode", manual=True, success=True))
        assert client.get("/api/campus").json()["buildings"][0]["rooms"][0]["manual_control"] is True


def test_sensor_ack_updates_snapshot_only_on_success():
    """Verifica que un ACK fallido (`success=False`) no altera el estado del sensor y solo un ACK exitoso lo actualiza."""
    store = CampusStateStore()
    common = {"command_id": "cmd-1", "building_id": "A", "room_id": "A101",
              "control": "sensor", "sensor_metric": "co2", "enabled": False}
    store.apply_event(RoomControlAck(**common, success=False))
    assert store.get_campus_snapshot()["buildings"][0]["rooms"][0]["sensor_enabled"]["co2"] is True
    store.apply_event(RoomControlAck(**common, success=True))
    assert store.get_campus_snapshot()["buildings"][0]["rooms"][0]["sensor_enabled"]["co2"] is False


def test_simulation_pause_requires_mqtt_and_ack_to_change_effective_state():
    """Comprueba que pausar la simulación requiere MQTT conectado y solo cambia `simulation_paused` cuando Edge confirma con ACK."""
    class FakeMqtt:
        is_connected = True
        published = []

        def connect(self):
            pass

        def disconnect(self):
            pass

        def publish_event(self, topic, event, qos=1):
            self.published.append((topic, event, qos))
            return True

    svc = ControlPlaneService(api_gateway_url="", enable_mqtt=False)
    with TestClient(create_app(svc)) as client:
        assert client.post("/api/system/simulation", json={"paused": True}).status_code == 503
        fake = FakeMqtt()
        svc.mqtt = fake
        response = client.post("/api/system/simulation", json={"paused": True})
        assert response.status_code == 200
        topic, command, qos = fake.published[0]
        assert (topic, qos, command.paused) == ("campus/edge/system/control", 1, True)
        assert client.get("/api/health").json()["simulation_paused"] is None
        svc.state.apply_event(SystemControlAck(command_id=command.event_id, paused=True, success=True))
        assert client.get("/api/health").json()["simulation_paused"] is True


@pytest.mark.asyncio
async def test_cloud_proxy_uses_cloud_when_available_and_falls_back_on_error():
    """Verifica que `CloudProxyClient` consulta AWS cuando responde 200 y hace fallback seguro a `local-mock` si AWS devuelve 500."""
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


@pytest.mark.asyncio
async def test_prediction_sends_live_building_features():
    store = CampusStateStore()
    for metric, value, unit in (("temperature", 23.0, "C"), ("occupancy", 12, "people"), ("energy", 250.0, "W")):
        store.apply_event(SensorReading(
            building_id="A", room_id="A101", sensor_id=f"A101-{metric}",
            metric=metric, value=value, unit=unit, fog_id="fog-a",
        ))
    sent = {}

    def handler(request: httpx.Request) -> httpx.Response:
        sent.update(json.loads(request.content)["features"])
        return httpx.Response(200, json={"predicted_energy_w": 260.0})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    proxy = CloudProxyClient(state_store=store, api_gateway_url="http://mock-cloud.local",
                             sign_requests=False, client=client)
    res = await proxy.predict_energy("A", {"occupancy": 40})
    assert res["source"] == "cloud"
    assert {"hour_sin", "hour_cos", "is_weekend"} <= set(sent)
    assert {k: sent[k] for k in ("occupancy", "temperature", "energy_w", "lighting_active_ratio")} == {
        "occupancy": 40, "temperature": 23.0, "energy_w": 250.0, "lighting_active_ratio": 1}
    await client.aclose()


@pytest.mark.asyncio
async def test_history_accepts_wrapped_cloud_response():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"count": 1, "items": [{"event_id": "c1", "event_type": "anomaly_detected"}]})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    proxy = CloudProxyClient(state_store=CampusStateStore(), api_gateway_url="http://mock-cloud.local",
                             sign_requests=False, client=client)
    res = await proxy.query_history(event_type="anomaly_detected")
    assert res == {"source": "cloud", "items": [{"event_id": "c1", "event_type": "anomaly_detected"}]}
    await client.aclose()
