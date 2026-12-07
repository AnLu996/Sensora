from __future__ import annotations

import argparse
import json
import logging
import random
import threading
import time

from edge.models.campus import Campus
from edge.publisher import MqttPublisher
from shared.schemas.events import ActuatorAck, RoomControlAck, RoomControlCommand, SystemControlAck, SystemControlCommand
from shared.schemas.mqtt_topics import MqttTopics

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)


def apply_system_control(runtime, topic, payload, publisher=None, lock=None):
    if topic != MqttTopics.EDGE_SYSTEM_CONTROL:
        return None
    try:
        cmd = SystemControlCommand.model_validate(payload)
    except Exception as exc:
        logger.warning("Invalid Edge system control: %s", exc)
        return None
    changes = {"paused": cmd.paused}
    if cmd.mode is not None:
        changes["mode"] = cmd.mode.value
    if lock is None:
        runtime.update(changes)
    else:
        with lock:
            runtime.update(changes)
    ack = SystemControlAck(
        command_id=cmd.event_id, trace_id=cmd.trace_id, paused=cmd.paused, mode=cmd.mode, success=True
    )
    if publisher and publisher.is_connected:
        publisher.publish(MqttTopics.EDGE_SYSTEM_ACK, json.loads(ack.to_json()), qos=1)
    return ack


def apply_room_control(campus, topic, payload, publisher=None, lock=None):
    """Apply a validated room input and acknowledge the state Edge actually changed."""
    try:
        cmd = RoomControlCommand.model_validate(payload)
    except Exception as exc:
        logger.warning("Invalid room control on %s: %s", topic, exc)
        return None
    if topic != MqttTopics.room_control(cmd.building_id, cmd.room_id):
        logger.warning("Room control topic and payload differ: %s", topic)
        return None

    def apply():
        room = campus.get_classroom(cmd.building_id, cmd.room_id)
        if room is None:
            raise ValueError("Aula no encontrada en Edge")
        if cmd.control == "environment":
            return room.set_environment(cmd.occupancy, cmd.temperature, cmd.co2)
        if cmd.control == "mode":
            room.manual_control = cmd.manual
            return {"manual": room.manual_control}
        room.set_sensor_enabled(cmd.sensor_metric, cmd.enabled)
        return {cmd.sensor_metric: cmd.enabled}

    success, applied, error = True, {}, None
    try:
        if lock is None:
            applied = apply()
        else:
            with lock:
                applied = apply()
    except (ValueError, KeyError) as exc:
        success, error = False, str(exc)
    ack = RoomControlAck(
        command_id=cmd.event_id, trace_id=cmd.trace_id, mode=cmd.mode,
        building_id=cmd.building_id, room_id=cmd.room_id, control=cmd.control,
        success=success, applied=applied, sensor_metric=cmd.sensor_metric,
        enabled=cmd.enabled, manual=cmd.manual, error=error,
    )
    if publisher and publisher.is_connected:
        publisher.publish(MqttTopics.room_control_ack(cmd.building_id, cmd.room_id),
                          json.loads(ack.to_json()), qos=1)
    return ack


def apply_actuator_command(
    campus: Campus,
    topic: str,
    payload: dict,
    publisher: MqttPublisher | None = None,
    lock: threading.Lock | None = None,
) -> ActuatorAck | None:
    """Execute an incoming ActuatorCommand on Campus and optionally publish ActuatorAck."""
    if "/actuator/" not in topic or topic.endswith("/ack"):
        return None

    room_id = payload.get("room_id")
    actuator_type = payload.get("actuator_type")
    action = payload.get("action")
    building_id = payload.get("building_id")
    if not all([room_id, actuator_type, action, building_id]):
        logger.warning("Ignoring malformed actuator command on %s: %s", topic, payload)
        return None

    success = False
    try:
        def execute():
            room = campus.get_classroom(building_id, room_id)
            if room is None:
                raise ValueError("Aula no encontrada en Edge")
            if room.manual_control and payload.get("fog_id") != "control-plane":
                raise ValueError("Aula en control manual")
            campus.execute_command(room_id, actuator_type, action)

        if lock is not None:
            with lock:
                execute()
        else:
            execute()
        success = True
        logger.info("Executed command %s.%s -> %s", room_id, actuator_type, action)
    except ValueError as exc:
        logger.warning("Failed to execute command on %s: %s", topic, exc)

    ack_kwargs = {
        "building_id": building_id,
        "room_id": room_id,
        "actuator_id": payload.get("actuator_id", f"{room_id}-{actuator_type}"),
        "action": action,
        "success": success,
        "fog_id": payload.get("fog_id", f"fog-{building_id.lower()}"),
        "mode": payload.get("mode", "fog-cloud"),
    }
    if payload.get("trace_id"):
        ack_kwargs["trace_id"] = payload["trace_id"]
    ack = ActuatorAck(**ack_kwargs)
    if publisher and publisher.is_connected:
        ack_topic = MqttTopics.actuator_ack(building_id, room_id, actuator_type)
        publisher.publish(ack_topic, json.loads(ack.to_json()), qos=1)
    return ack


def main() -> None:
    parser = argparse.ArgumentParser(description="CampusPulse Edge Simulator")
    parser.add_argument("--buildings", type=int, default=3)
    parser.add_argument("--rooms", type=int, default=4)
    parser.add_argument("--interval", type=float, default=2.0)
    parser.add_argument("--mode", choices=["fog-cloud", "cloud-only"], default="fog-cloud")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--mqtt-host", default="localhost")
    parser.add_argument("--mqtt-port", type=int, default=18830)
    parser.add_argument("--mqtt-alt-host", default=None)
    parser.add_argument("--mqtt-alt-port", type=int, default=None)
    parser.add_argument("--no-mqtt", action="store_true", help="Run without MQTT (stdout only)")
    args = parser.parse_args()

    if args.buildings < 1 or args.rooms < 1 or args.interval <= 0:
        parser.error("Parameters must be positive")

    random.seed(args.seed)

    campus = Campus(building_count=args.buildings, rooms_per_building=args.rooms)
    campus_lock = threading.Lock()
    runtime = {"paused": False, "mode": args.mode}
    summary = campus.get_summary()

    print("=" * 52)
    print("           CAMPUSPULSE EDGE SIMULATOR")
    print("=" * 52)
    print(f"Buildings : {summary['buildings']}")
    print(f"Classrooms: {summary['classrooms']}")
    print(f"Sensors   : {summary['sensors']}")
    print(f"Actuators : {summary['actuators']}")
    print(f"Mode      : {args.mode}")
    print(f"Interval  : {args.interval} seconds")
    print(f"MQTT      : {'disabled' if args.no_mqtt else f'{args.mqtt_host}:{args.mqtt_port}'}")
    print("=" * 52)

    publisher: MqttPublisher | None = None
    if not args.no_mqtt:
        publisher = MqttPublisher(
            host=args.mqtt_host,
            port=args.mqtt_port,
            alt_host=args.mqtt_alt_host,
            alt_port=args.mqtt_alt_port,
            client_id="campuspulse-edge",
            on_command=lambda topic, payload: (
                apply_system_control(runtime, topic, payload, publisher=publisher, lock=campus_lock)
                if topic == MqttTopics.EDGE_SYSTEM_CONTROL else
                apply_room_control(campus, topic, payload, publisher=publisher, lock=campus_lock)
                if topic.endswith("/control") else
                apply_actuator_command(campus, topic, payload, publisher=publisher, lock=campus_lock)
            ),
        )
        publisher.connect()
        time.sleep(0.5)  # wait for connection

    tick = 0
    total_events = 0
    published = 0

    try:
        while True:
            start = time.monotonic()

            with campus_lock:
                if not runtime["paused"]:
                    campus.update(args.interval)
                    events = campus.collect_events(runtime["mode"])
                else:
                    events = []
                summary = campus.get_summary()

            tick += 1
            total_events += len(events)

            for event in events:
                if publisher and publisher.is_connected:
                    topic = MqttTopics.sensor_reading(
                        event["building_id"],
                        event["room_id"],
                        event["metric"],
                    )
                    if publisher.publish(topic, event):
                        published += 1
                if args.verbose:
                    print(json.dumps(event))

            mqtt_status = ""
            if publisher:
                mqtt_status = f" | MQTT: {'ok' if publisher.is_connected else 'reconnecting'}"

            logger.info(
                "[Tick %04d] Events: %4d | People: %4d | Power: %7.2f W | "
                "Total: %d | Published: %d%s",
                tick, len(events), summary["occupancy"],
                summary["energy"], total_events, published,
                f"{mqtt_status} | PAUSED" if runtime["paused"] else mqtt_status,
            )

            elapsed = time.monotonic() - start
            time.sleep(max(0.0, args.interval - elapsed))

    except KeyboardInterrupt:
        logger.info("Simulator stopped. Total events: %d | Published: %d", total_events, published)
    finally:
        if publisher:
            publisher.disconnect()


if __name__ == "__main__":
    main()
