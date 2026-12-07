class MqttTopics:
    EDGE_SYSTEM_CONTROL = "campus/edge/system/control"
    EDGE_SYSTEM_ACK = "campus/edge/system/ack"
    @staticmethod
    def room_control(building_id: str, room_id: str) -> str:
        return f"campus/building/{building_id}/room/{room_id}/control"

    @staticmethod
    def room_control_ack(building_id: str, room_id: str) -> str:
        return f"campus/building/{building_id}/room/{room_id}/control/ack"

    @staticmethod
    def sensor_reading(building_id: str, room_id: str, metric: str) -> str:
        return f"campus/building/{building_id}/room/{room_id}/sensor/{metric}"

    @staticmethod
    def actuator_command(building_id: str, room_id: str, actuator_type: str) -> str:
        return f"campus/building/{building_id}/room/{room_id}/actuator/{actuator_type}"

    @staticmethod
    def actuator_ack(building_id: str, room_id: str, actuator_type: str) -> str:
        return f"campus/building/{building_id}/room/{room_id}/actuator/{actuator_type}/ack"

    @staticmethod
    def anomaly(building_id: str, room_id: str) -> str:
        return f"campus/building/{building_id}/room/{room_id}/anomaly"

    @staticmethod
    def fog_heartbeat(fog_id: str) -> str:
        return f"campus/fog/{fog_id}/heartbeat"

    @staticmethod
    def fog_command(fog_id: str) -> str:
        return f"campus/fog/{fog_id}/command"

    @staticmethod
    def building_subscribe(building_id: str) -> str:
        return f"campus/building/{building_id}/#"

    FAILOVER = "campus/coordinator/failover"
    COORDINATOR_COMMAND = "campus/coordinator/command"
