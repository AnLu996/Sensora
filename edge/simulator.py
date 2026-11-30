
import argparse
import json
import random
import time

from edge.models.campus import Campus


def main():
    parser = argparse.ArgumentParser(
        description="CampusPulse Edge Simulator"
    )

    parser.add_argument(
        "--buildings", type=int, default=3
    )
    parser.add_argument(
        "--rooms", type=int, default=4
    )
    parser.add_argument(
        "--interval", type=float, default=2
    )
    parser.add_argument(
        "--mode",
        choices=["fog-cloud", "cloud-only"],
        default="fog-cloud"
    )
    parser.add_argument(
        "--seed", type=int, default=42
    )
    parser.add_argument(
        "--verbose", action="store_true"
    )

    args = parser.parse_args()

    if (
        args.buildings < 1
        or args.rooms < 1
        or args.interval <= 0
    ):
        parser.error("Parameters must be positive")

    random.seed(args.seed)

    campus = Campus(
        building_count=args.buildings,
        rooms_per_building=args.rooms
    )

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
    print("=" * 52)

    tick = 0
    total_events = 0

    try:
        while True:
            start = time.monotonic()

            campus.update(args.interval)

            events = campus.collect_events(args.mode)

            tick += 1
            total_events += len(events)

            summary = campus.get_summary()

            print(
                f"[Tick {tick:04d}] "
                f"Events: {len(events):4d} | "
                f"People: {summary['occupancy']:4d} | "
                f"Power: {summary['energy']:.2f} W | "
                f"Total events: {total_events}"
            )

            if args.verbose:
                for event in events:
                    print(json.dumps(event))

            elapsed = time.monotonic() - start

            time.sleep(
                max(0, args.interval - elapsed)
            )

    except KeyboardInterrupt:
        print("\nSimulator stopped.")
        print(f"Total events: {total_events}")


if __name__ == "__main__":
    main()
