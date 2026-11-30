
from .classroom import Classroom


class Building:

    def __init__(self, building_id, room_count=4):
        self.building_id = building_id

        self.classrooms = [
            Classroom(
                building_id,
                f"{building_id}{101 + i}"
            )
            for i in range(room_count)
        ]

    def update(self, dt=2.0):
        for classroom in self.classrooms:
            classroom.update(dt)

    def collect_events(self, mode="fog-cloud"):
        events = []

        for classroom in self.classrooms:
            events.extend(
                classroom.collect_events(mode)
            )

        return events
