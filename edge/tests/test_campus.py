
from edge.models.campus import Campus
import random
import pytest


@pytest.fixture(autouse=True)
def deterministic_random():
    random.seed(42)

def test_default_campus():
    campus = Campus()

    summary = campus.get_summary()

    assert summary["buildings"] == 3
    assert summary["classrooms"] == 12
    assert summary["sensors"] == 48
    assert summary["actuators"] == 36


def test_event_generation():
    campus = Campus()

    campus.update()

    events = campus.collect_events()

    assert len(events) == 48

    event_ids = {
        event["event_id"] for event in events
    }

    assert len(event_ids) == 48


def test_sensor_disconnect():
    campus = Campus(1, 1)

    room = campus.get_classroom("A101")

    room.sensors["temperature"].disconnect()

    assert len(campus.collect_events()) == 3

    room.sensors["temperature"].reconnect()

    assert len(campus.collect_events()) == 4


def test_ventilation_reduces_co2():
    campus = Campus(1, 1)

    room = campus.get_classroom("A101")
    room.occupancy = 35
    room.co2 = 1500

    initial_co2 = room.co2

    campus.execute_command(
        "A101", "ventilation", "on"
    )

    for _ in range(10):
        campus.update(2)

    assert room.co2 < initial_co2


def test_lighting_consumption():
    campus = Campus(1, 1)

    room = campus.get_classroom("A101")

    room.update()
    initial_energy = room.energy

    campus.execute_command(
        "A101", "lighting", "off"
    )

    room.update()

    assert room.energy < initial_energy


def test_scalability():
    campus = Campus(10, 25)

    events = campus.collect_events()

    assert len(events) == 1000


def test_cloud_only_mode():
    campus = Campus(1, 1)

    events = campus.collect_events("cloud-only")

    assert all(
        event["mode"] == "cloud-only"
        for event in events
    )
