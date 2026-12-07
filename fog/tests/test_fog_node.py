import pytest
from fastapi.testclient import TestClient

from fog.heartbeat import HeartbeatManager
from fog.main import FogNode, create_app
from shared.schemas.events import SensorReading


def test_heartbeat_interval_and_failover():
    """Verifica que `HeartbeatManager` emite latidos cada 2 s y actualiza edificios y `epoch` tras recibir un failover."""
    hb = HeartbeatManager(fog_id="fog-a", building_id="A", interval_seconds=2.0)

    first = hb.maybe_emit(active_sensors=16, now=0.0)
    assert first is not None
    assert first.epoch == 0
    assert first.building_id == "A"
    assert first.active_sensors == 16

    # Too soon
    assert hb.maybe_emit(active_sensors=16, now=1.5) is None

    # After interval
    hb.apply_failover("B", new_epoch=1)
    second = hb.maybe_emit(active_sensors=32, now=2.0)
    assert second is not None
    assert second.epoch == 1
    assert second.building_id == "A,B"
    assert second.active_sensors == 32


@pytest.mark.asyncio
async def test_fog_node_end_to_end_local_pipeline(tmp_path):
    """Prueba E2E local del nodo Fog: recibe lectura >28 °C, dispara anomalía + AC ON, agrega a los 30 s, detecta timeout y guarda en SQLite."""
    node = FogNode(
        fog_id="fog-a",
        building_id="A",
        api_gateway_url="",  # offline local mode -> keeps events in SQLite outbox
        aggregation_window=30,
        outbox_path=str(tmp_path / "fog.db"),
        enable_mqtt=False,
    )
    await node.start()

    reading = SensorReading(
        building_id="A",
        room_id="A101",
        sensor_id="A101-temperature",
        metric="temperature",
        value=29.8,
        unit="C",
        fog_id="fog-a",
    )
    emitted = await node.process_reading(reading, now=0.0)
    assert len(emitted) == 2  # anomaly + AC on command

    # Tick at 30s flushes aggregate and checks timeouts
    summary = await node.tick(now=30.0)
    assert summary["aggregates"] == 1
    assert summary["timeouts"] == 1  # no reading since t=0 -> 30s >= 10s

    status = await node.get_status()
    assert status["readings_processed"] == 1
    assert status["commands_emitted"] == 1
    assert status["aggregates_emitted"] == 1
    assert status["anomalies_emitted"] == 2  # temp high + sensor timeout
    assert status["outbox_pending"] == 4

    await node.stop()


def test_fog_http_health_and_metrics(tmp_path):
    """Verifica que los endpoints HTTP `/health` y `/metrics` del nodo Fog responden 200 con su `fog_id` y edificios asignados."""
    node = FogNode(
        fog_id="fog-a",
        building_id="A",
        api_gateway_url="",
        outbox_path=str(tmp_path / "http.db"),
        enable_mqtt=False,
    )
    app = create_app(node)
    with TestClient(app) as client:
        r_health = client.get("/health")
        assert r_health.status_code == 200
        assert r_health.json()["fog_id"] == "fog-a"

        r_metrics = client.get("/metrics")
        assert r_metrics.status_code == 200
        assert r_metrics.json()["buildings"] == ["A"]


@pytest.mark.asyncio
async def test_simulated_failure_and_cloud_cut(tmp_path):
    from fog.main import FogNode
    from shared.schemas.events import SensorReading

    node = FogNode(fog_id="fog-a", building_id="A", outbox_path=str(tmp_path / "o.db"),
                   api_gateway_url="http://cloud.invalid", enable_mqtt=False)
    await node.start()
    hot = SensorReading(building_id="A", room_id="A101", sensor_id="A101-temperature",
                        metric="temperature", value=31, unit="C", fog_id="fog-a")

    node._handle_fog_command({"action": "simulate_failure", "enabled": True})
    assert await node.process_reading(hot) == []

    node._handle_fog_command({"action": "simulate_failure", "enabled": False})
    node._handle_fog_command({"action": "cloud_link", "enabled": False})
    assert await node.process_reading(hot)  # sigue decidiendo sin nube
    assert (await node.forwarder.flush_once()).attempted == 0
    assert await node.outbox.pending_count() > 0
    await node.stop()
