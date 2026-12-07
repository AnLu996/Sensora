from failover import FogCoordinator
from state import CampusStateStore

from shared.schemas.events import (
    ActuatorAck,
    ActuatorCommand,
    AnomalyDetected,
    FogHeartbeat,
    SensorReading,
)


def test_campus_state_tracks_readings_actuators_and_queries():
    """Verifica que `CampusStateStore` acumula lecturas, actualiza actuadores al recibir ACK, registra anomalías y filtra por `trace_id`."""
    store = CampusStateStore(max_events=10)

    r1 = SensorReading(
        building_id="A",
        room_id="A101",
        sensor_id="A101-temperature",
        metric="temperature",
        value=29.5,
        unit="C",
        fog_id="fog-a",
    )
    r2 = SensorReading(
        building_id="A",
        room_id="A101",
        sensor_id="A101-energy",
        metric="energy",
        value=850.0,
        unit="W",
        fog_id="fog-a",
    )
    cmd = ActuatorCommand(
        trace_id=r1.trace_id,
        building_id="A",
        room_id="A101",
        actuator_id="A101-ac",
        actuator_type="ac",
        action="on",
        fog_id="fog-a",
    )
    anom = AnomalyDetected(
        trace_id=r1.trace_id,
        building_id="A",
        room_id="A101",
        sensor_id="A101-temperature",
        metric="temperature",
        value=29.5,
        threshold=28.0,
        fog_id="fog-a",
        rule_name="temperature_high",
    )

    for ev in (r1, r2, cmd, anom):
        store.apply_event(ev)

    campus = store.get_campus_snapshot()
    assert campus["building_count"] == 1
    assert campus["room_count"] == 1
    assert campus["total_energy_w"] == 850.0
    room = campus["buildings"][0]["rooms"][0]
    assert room["actuators"]["ac"] is False
    store.apply_event(ActuatorAck(
        trace_id=cmd.trace_id, building_id="A", room_id="A101",
        actuator_id="A101-ac", action="on", success=True, fog_id="fog-a",
    ))
    assert store.get_campus_snapshot()["buildings"][0]["rooms"][0]["actuators"]["ac"] is True
    assert room["metrics"]["temperature"] == 29.5
    assert len(campus["recent_anomalies"]) == 1

    traced = store.query_events(trace_id=r1.trace_id)
    assert len(traced) == 4
    assert store.get_event(cmd.event_id)["event_type"] == "actuator_command"


def test_fog_coordinator_failover_and_recovery():
    """Verifica el failover Fog por heartbeat: tras 6 s sin latido de `fog-a`, reasigna el Edificio A a `fog-b` incrementando `epoch`."""
    coord = FogCoordinator(failover_timeout=6.0)

    coord.record_heartbeat(FogHeartbeat(fog_id="fog-a", building_id="A", active_sensors=16, epoch=0), now=0.0)
    coord.record_heartbeat(FogHeartbeat(fog_id="fog-b", building_id="B", active_sensors=16, epoch=0), now=0.0)
    coord.record_heartbeat(FogHeartbeat(fog_id="fog-c", building_id="C", active_sensors=16, epoch=0), now=0.0)

    # At t=4s fog-b & fog-c still alive, fog-a last seen at t=0s -> no failover yet
    coord.record_heartbeat(FogHeartbeat(fog_id="fog-b", building_id="B", active_sensors=16, epoch=0), now=4.0)
    coord.record_heartbeat(FogHeartbeat(fog_id="fog-c", building_id="C", active_sensors=16, epoch=0), now=4.0)
    assert coord.check_failovers(now=4.0) == []

    # At t=6.5s fog-a has timed out (>= 6.0s)
    actions = coord.check_failovers(now=6.5)
    assert len(actions) == 1
    backup_id, failover_event, cmd_payload = actions[0]
    assert backup_id == "fog-b"
    assert failover_event.failed_fog_id == "fog-a"
    assert failover_event.affected_building_id == "A"
    assert failover_event.epoch == 1
    assert cmd_payload == {
        "action": "assign_building",
        "building_id": "A",
        "epoch": 1,
        "failed_fog_id": "fog-a",
    }

    arch = coord.get_architecture_snapshot()
    nodes = {n["fog_id"]: n for n in arch["nodes"]}
    assert nodes["fog-a"]["status"] == "failed"
    assert nodes["fog-a"]["buildings"] == []
    assert set(nodes["fog-b"]["buildings"]) == {"B", "A"}
    assert len(arch["recent_failovers"]) == 1


def test_primary_recovers_its_building_after_failover():
    coordinator = FogCoordinator(failover_timeout=6.0)

    def beat(fog_id, buildings, now):
        coordinator.record_heartbeat(
            FogHeartbeat(fog_id=fog_id, building_id=buildings, active_sensors=16, epoch=0), now=now)

    beat("fog-a", "A", 0.0)
    beat("fog-b", "B", 0.0)
    beat("fog-b", "B", 7.0)
    assert len(coordinator.check_failovers(now=7.0)) == 1

    beat("fog-a", "A", 8.0)
    beat("fog-b", "B,A", 8.1)  # heartbeat atrasado del respaldo
    nodes = {n["fog_id"]: n["buildings"] for n in coordinator.get_architecture_snapshot()["nodes"]}
    assert nodes["fog-a"] == ["A"] and nodes["fog-b"] == ["B"]
    assert [(f, p["action"]) for f, p in coordinator.pop_releases()] == [("fog-b", "release_building")]
