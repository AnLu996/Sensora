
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

    def get_building(self, building_id: str):
        for building in self.buildings:
            if building.building_id == building_id:
                return building
        return None

    def get_classroom(self, building_id_or_room: str, room_id: str | None = None):
        # Support both get_classroom("A101") and get_classroom("A", "A101")
        if room_id is None:
            target_room = building_id_or_room
            for building in self.buildings:
                for classroom in building.classrooms:
                    if classroom.room_id == target_room:
                        return classroom
        else:
            building = self.get_building(building_id_or_room)
            if building:
                for classroom in building.classrooms:
                    if classroom.room_id == room_id:
                        return classroom
        return None

    def execute_command(self, room_id, actuator_type, action):
        classroom = self.get_classroom(room_id)
        if classroom is None:
            raise ValueError(f"Classroom {room_id} not found")
        return classroom.execute_command(actuator_type, action)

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
