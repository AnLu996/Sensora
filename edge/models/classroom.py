
import random

from .sensor import Sensor
from .actuator import Actuator


class Classroom:

    def __init__(self, building_id, room_id):
        self.building_id = building_id
        self.room_id = room_id
        self.capacity = 40
        self.manual_control = False

        # Initial environmental conditions
        self.temperature = random.uniform(21, 25)
        self.co2 = random.uniform(420, 650)
        self.occupancy = random.randint(0, 30)
        self.energy = 0.0

        # Virtual sensors
        metrics = {
            "temperature": "C",
            "co2": "ppm",
            "occupancy": "people",
            "energy": "W"
        }

        self.sensors = {
            metric: Sensor(
                sensor_id=f"{room_id}-{metric}",
                building_id=building_id,
                room_id=room_id,
                metric=metric,
                unit=unit
            )
            for metric, unit in metrics.items()
        }

        # Virtual actuators
        self.actuators = {
            "ventilation": Actuator(
                f"{room_id}-ventilation",
                "ventilation"
            ),
            "ac": Actuator(
                f"{room_id}-ac",
                "ac"
            ),
            "lighting": Actuator(
                f"{room_id}-lighting",
                "lighting",
                state=True
            )
        }

    def update(self, dt=2.0):

        # Occupancy changes occasionally
        if random.random() < 0.10:
            change = random.choice([-2, -1, 0, 1, 2])

            self.occupancy = max(
                0,
                min(self.capacity, self.occupancy + change)
            )

        ventilation = self.actuators["ventilation"].state
        ac = self.actuators["ac"].state
        lighting = self.actuators["lighting"].state

        # Temperature target
        target_temperature = 22 + self.occupancy * 0.18

        if ac:
            target_temperature -= 4.0

        if ventilation:
            target_temperature -= 0.8

        # Gradual temperature evolution
        alpha_temp = min(dt / 40.0, 1.0)

        self.temperature += (
            target_temperature - self.temperature
        ) * alpha_temp

        # CO2 target
        if ventilation:
            target_co2 = 420 + self.occupancy * 8
        else:
            target_co2 = 420 + self.occupancy * 30

        # Gradual CO2 evolution
        alpha_co2 = min(dt / 30.0, 1.0)

        self.co2 += (
            target_co2 - self.co2
        ) * alpha_co2

        # Electrical power consumption
        self.energy = (
            35
            + self.occupancy * 3
            + (180 if lighting else 0)
            + (650 if ac else 0)
            + (80 if ventilation else 0)
        )

        self.energy += random.uniform(-5, 5)

    def collect_events(self, mode="fog-cloud"):
        values = {
            "temperature": round(self.temperature, 2),
            "co2": round(self.co2, 2),
            "occupancy": self.occupancy,
            "energy": round(self.energy, 2)
        }

        events = []

        for metric, sensor in self.sensors.items():
            event = sensor.read(values[metric], mode)

            if event is not None:
                events.append(event)

        return events

    def execute_command(self, actuator_type, action):
        if actuator_type not in self.actuators:
            raise ValueError("Unknown actuator")

        return self.actuators[actuator_type].execute(action)

    def set_environment(self, occupancy=None, temperature=None, co2=None):
        if occupancy is not None:
            self.occupancy = occupancy
        if temperature is not None:
            self.temperature = temperature
        if co2 is not None:
            self.co2 = co2
        return {key: getattr(self, key) for key in ("occupancy", "temperature", "co2")}

    def set_sensor_enabled(self, metric, enabled):
        sensor = self.sensors[metric]
        if enabled:
            sensor.reconnect()
        else:
            sensor.disconnect()
