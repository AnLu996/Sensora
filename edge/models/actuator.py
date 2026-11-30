
from dataclasses import dataclass


@dataclass
class Actuator:
    actuator_id: str
    actuator_type: str
    state: bool = False

    def execute(self, action):
        if action == "on":
            self.state = True

        elif action == "off":
            self.state = False

        else:
            raise ValueError(
                f"Invalid action: {action}"
            )

        return self.state

    def get_status(self):
        return {
            "actuator_id": self.actuator_id,
            "actuator_type": self.actuator_type,
            "state": self.state
        }
