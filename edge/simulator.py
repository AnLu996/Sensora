from __future__ import annotations

import argparse
import json
import logging
import random
import time

from edge.models.campus import Campus
from edge.publisher import MqttPublisher
from shared.schemas.mqtt_topics import MqttTopics

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)


def _handle_command(topic: str, payload: dict) -> None:
    logger.info("Command received on %s: %s", topic, payload)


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
            on_command=_handle_command,
        )
        publisher.connect()
        time.sleep(0.5)  # wait for connection

    tick = 0
    total_events = 0
    published = 0

    try:
        while True:
            start = time.monotonic()

            campus.update(args.interval)
            events = campus.collect_events(args.mode)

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

            summary = campus.get_summary()
            mqtt_status = ""
            if publisher:
                mqtt_status = f" | MQTT: {'ok' if publisher.is_connected else 'reconnecting'}"

            logger.info(
                "[Tick %04d] Events: %4d | People: %4d | Power: %7.2f W | "
                "Total: %d | Published: %d%s",
                tick, len(events), summary["occupancy"],
                summary["energy"], total_events, published, mqtt_status,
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
