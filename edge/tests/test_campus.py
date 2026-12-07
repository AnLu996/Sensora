
from edge.models.campus import Campus
from edge.simulator import apply_actuator_command, apply_room_control, apply_system_control
from shared.schemas.events import RoomControlCommand, SystemControlCommand
from shared.schemas.mqtt_topics import MqttTopics
import random
import pytest


@pytest.fixture(autouse=True)
def deterministic_random():
    random.seed(42)

def test_default_campus():
    """Verifica la topología por defecto del campus: 3 edificios, 12 aulas, 48 sensores y 36 actuadores."""
    campus = Campus()

    summary = campus.get_summary()

    assert summary["buildings"] == 3
    assert summary["classrooms"] == 12
    assert summary["sensors"] == 48
    assert summary["actuators"] == 36


def test_event_generation():
    """Comprueba que un ciclo de lectura genera 48 eventos con `event_id` único por cada sensor activo."""
    campus = Campus()

    campus.update()

    events = campus.collect_events()

    assert len(events) == 48

    event_ids = {
        event["event_id"] for event in events
    }

    assert len(event_ids) == 48


def test_sensor_disconnect():
    """Verifica que desconectar un sensor detiene su emisión (4 -> 3 lecturas) y reconectarlo la restaura."""
    campus = Campus(1, 1)

    room = campus.get_classroom("A101")

    room.sensors["temperature"].disconnect()

    assert len(campus.collect_events()) == 3

    room.sensors["temperature"].reconnect()

    assert len(campus.collect_events()) == 4


def test_ventilation_reduces_co2():
    """Comprueba que encender el actuador `ventilation` reduce el nivel de CO₂ en un aula saturada."""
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
    """Verifica que apagar `lighting` disminuye el consumo energético (W) del aula."""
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
    """Prueba de escalabilidad del simulador: 10 edificios × 25 aulas × 4 sensores = 1000 eventos por tick."""
    campus = Campus(10, 25)

    events = campus.collect_events()

    assert len(events) == 1000


def test_cloud_only_mode():
    """Verifica que al recolectar en modo `cloud-only` todos los eventos llevan `mode='cloud-only'`."""
    campus = Campus(1, 1)

    events = campus.collect_events("cloud-only")

    assert all(
        event["mode"] == "cloud-only"
        for event in events
    )


def test_apply_actuator_command_executes_and_acks():
    """Comprueba que un comando MQTT enciende el actuador, retorna ACK exitoso e ignora tópicos `/ack` para evitar bucles."""
    campus = Campus(1, 1)
    room = campus.get_classroom("A101")
    assert room.actuators["ac"].state is False

    ack = apply_actuator_command(
        campus,
        "campus/building/A/room/A101/actuator/ac",
        {
            "building_id": "A",
            "room_id": "A101",
            "actuator_id": "A101-ac",
            "actuator_type": "ac",
            "action": "on",
            "fog_id": "fog-a",
        },
    )

    assert ack is not None
    assert ack.success is True
    assert room.actuators["ac"].state is True

    # Ack topics must be ignored to prevent loops
    assert (
        apply_actuator_command(
            campus,
            "campus/building/A/room/A101/actuator/ac/ack",
            {"building_id": "A", "room_id": "A101", "actuator_type": "ac", "action": "off"},
        )
        is None
    )


def test_room_controls_change_edge_and_sensor_emission():
    """Verifica controles remotos desde la UI: ajustar ambiente (ocupación/temp/CO₂), activar/desactivar sensores y rechazar rangos inválidos."""
    campus = Campus(1, 1)
    room = campus.get_classroom("A", "A101")
    topic = MqttTopics.room_control("A", "A101")

    environment = RoomControlCommand(
        building_id="A", room_id="A101", control="environment",
        occupancy=32, temperature=30.5, co2=1800,
    )
    ack = apply_room_control(campus, topic, environment.model_dump(mode="json"))
    assert ack.success and ack.command_id == environment.event_id
    assert (room.occupancy, room.temperature, room.co2) == (32, 30.5, 1800)
    assert ack.applied["co2"] == 1800

    off = RoomControlCommand(
        building_id="A", room_id="A101", control="sensor",
        sensor_metric="co2", enabled=False,
    )
    assert apply_room_control(campus, topic, off.model_dump(mode="json")).success
    assert "co2" not in {event["metric"] for event in room.collect_events()}
    on = off.model_copy(update={"enabled": True})
    assert apply_room_control(campus, topic, on.model_dump(mode="json")).success
    assert "co2" in {event["metric"] for event in room.collect_events()}

    assert apply_room_control(campus, topic, {**environment.model_dump(mode="json"), "occupancy": 41}) is None
    assert room.occupancy == 32
    assert apply_room_control(campus, MqttTopics.room_control("B", "B101"), environment.model_dump(mode="json")) is None


def test_system_pause_requires_valid_topic_and_returns_ack():
    """Verifica que pausar el simulador exige el tópico oficial `campus/edge/system/control` y devuelve ACK."""
    runtime = {"paused": False}
    command = SystemControlCommand(paused=True)
    ack = apply_system_control(runtime, MqttTopics.EDGE_SYSTEM_CONTROL, command.model_dump(mode="json"))
    assert runtime["paused"] is True
    assert ack.success and ack.command_id == command.event_id
    assert apply_system_control(runtime, "wrong/topic", command.model_dump(mode="json")) is None
    assert runtime["paused"] is True


def test_manual_mode_rejects_fog_command_and_accepts_operator_command():
    """Comprueba que en modo manual del aula se rechazan órdenes automáticas de Fog (`fog-a`), pero se aceptan las del operador (`control-plane`)."""
    campus = Campus(1, 1)
    room = campus.get_classroom("A", "A101")
    command = RoomControlCommand(building_id="A", room_id="A101", control="mode", manual=True)
    ack = apply_room_control(campus, MqttTopics.room_control("A", "A101"), command.model_dump(mode="json"))
    assert ack.success and ack.applied == {"manual": True}
    assert room.manual_control is True

    payload = {"building_id": "A", "room_id": "A101", "actuator_type": "ac", "action": "on", "fog_id": "fog-a"}
    rejected = apply_actuator_command(campus, MqttTopics.actuator_command("A", "A101", "ac"), payload)
    assert rejected.success is False
    assert room.actuators["ac"].state is False

    accepted = apply_actuator_command(campus, MqttTopics.actuator_command("A", "A101", "ac"), {**payload, "fog_id": "control-plane"})
    assert accepted.success is True
    assert room.actuators["ac"].state is True


def test_system_control_switches_processing_mode():
    from edge.simulator import apply_system_control
    from shared.schemas.events import Mode, SystemControlCommand
    from shared.schemas.mqtt_topics import MqttTopics

    runtime = {"paused": False, "mode": "fog-cloud"}
    command = SystemControlCommand(paused=False, mode=Mode.CLOUD_ONLY)
    ack = apply_system_control(runtime, MqttTopics.EDGE_SYSTEM_CONTROL, command.model_dump(mode="json"))
    assert runtime["mode"] == "cloud-only" and ack.mode == Mode.CLOUD_ONLY

    pause = SystemControlCommand(paused=True)  # pausar no cambia el modo
    apply_system_control(runtime, MqttTopics.EDGE_SYSTEM_CONTROL, pause.model_dump(mode="json"))
    assert runtime == {"paused": True, "mode": "cloud-only"}
