import json

from fog.mqtt_subscriber import MqttSubscriber
from shared.schemas.events import SensorReading
from shared.schemas.mqtt_topics import MqttTopics


def test_mqtt_subscriber_validates_and_deduplicates():
    """Verifica que el suscriptor MQTT valida con Pydantic, descarta duplicados QoS 1 por `event_id` y rechaza JSON inválido o incompleto."""
    received: list[SensorReading] = []
    sub = MqttSubscriber(fog_id="fog-a", buildings=["A"], on_reading=received.append)

    reading = SensorReading(
        building_id="A",
        room_id="A101",
        sensor_id="A101-temperature",
        metric="temperature",
        value=24.2,
        unit="C",
        fog_id="fog-a",
    )
    topic = MqttTopics.sensor_reading("A", "A101", "temperature")

    # First delivery accepted
    assert sub.handle_raw_message(topic, reading.to_json()) is not None
    # QoS 1 duplicate dropped
    assert sub.handle_raw_message(topic, reading.to_json()) is None
    # Invalid JSON dropped
    assert sub.handle_raw_message(topic, "{not-valid") is None
    # Missing required fields dropped
    assert sub.handle_raw_message(topic, json.dumps({"event_type": "sensor_reading"})) is None

    assert len(received) == 1
    assert sub.stats.accepted == 1
    assert sub.stats.duplicates == 1
    assert sub.stats.invalid == 2


def test_mqtt_subscriber_routes_fog_commands():
    """Comprueba que los mensajes recibidos en `campus/fog/{id}/command` se enrutan al callback de reasignación de edificios."""
    commands: list[dict] = []
    sub = MqttSubscriber(fog_id="fog-a", buildings=["A"], on_fog_command=commands.append)

    cmd_topic = MqttTopics.fog_command("fog-a")
    sub.handle_raw_message(
        cmd_topic,
        json.dumps({"action": "assign_building", "building_id": "B", "epoch": 2}),
    )

    assert len(commands) == 1
    assert commands[0]["building_id"] == "B"
