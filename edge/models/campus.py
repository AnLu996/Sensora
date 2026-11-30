
from .building import Building


class Campus:

    def __init__(
        self,
        building_count=3,
        rooms_per_building=4
    ):
        self.buildings = [
            Building(
                chr(65 + i) if i < 26 else f"B{i + 1}",
                rooms_per_building
            )
            for i in range(building_count)
        ]

    def update(self, dt=2.0):
        for building in self.buildings:
            building.update(dt)

    def collect_events(self, mode="fog-cloud"):
        events = []

        for building in self.buildings:
            events.extend(
                building.collect_events(mode)
            )

        return events

    def get_classroom(self, room_id):
        for building in self.buildings:
            for classroom in building.classrooms:
                if classroom.room_id == room_id:
                    return classroom

        raise ValueError(
            f"Classroom {room_id} not found"
        )

    def execute_command(
        self,
        room_id,
        actuator_type,
        action
    ):
        classroom = self.get_classroom(room_id)

        return classroom.execute_command(
            actuator_type,
            action
        )

    def get_summary(self):
        rooms = [
            room
            for building in self.buildings
            for room in building.classrooms
        ]

        return {
            "buildings": len(self.buildings),
            "classrooms": len(rooms),
            "sensors": sum(
                len(r.sensors) for r in rooms
            ),
            "actuators": sum(
                len(r.actuators) for r in rooms
            ),
            "occupancy": sum(
                r.occupancy for r in rooms
            ),
            "energy": round(
                sum(r.energy for r in rooms), 2
            )
        }
